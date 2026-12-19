"""Dashboard API: reports what the pipeline tables hold, and saves review decisions.

One configured user signs in with a signed session cookie, and every data
route needs it.
"""

import csv
import hashlib
import hmac
import io
import json
import os
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Literal

import boto3
import openpyxl
import pypdfium2
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Cookie, Depends, FastAPI, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared"))
from pipeline_shared import config
from pipeline_shared.decisions import ANSWERS, supplier_price

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("CONFIG_DIR", os.path.join(ROOT, "config"))

ENDPOINT = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")
USER = os.environ.get("DASHBOARD_USER", "demo")
PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "demo123")
SECRET = os.environ.get("DASHBOARD_SECRET", "change-me-session-secret").encode()
BUCKET = os.environ.get("RAW_BUCKET", "raw-supplier-data")
SAMPLE_LINES = 5
ACCURACY_FILE = os.path.join(ROOT, os.environ.get("ACCURACY_FILE") or "docs/accuracy.json")
CACHE_TTL_S = 15
MAX_REJECTS = 200

SOURCES = {
    "scrape": "Website",
    "email": "Email, spreadsheet",
    "email_pdf": "Email, PDF",
    "email_scan": "Email, scanned PDF",
    "api": "API",
    "file_drop": "File drop",
}
VERDICTS = ("BUY", "WATCH", "SKIP", "NO_DATA")

app = FastAPI(title="profitability-dashboard-api")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

AWS = {
    "endpoint_url": ENDPOINT,
    "region_name": os.environ.get("AWS_DEFAULT_REGION", "eu-west-2"),
    "config": Config(connect_timeout=3, read_timeout=10, retries={"total_max_attempts": 2}),
}
ddb = boto3.resource("dynamodb", **AWS)
sqs = boto3.client("sqs", **AWS)
s3 = boto3.client("s3", **AWS)


@app.exception_handler(RequestValidationError)
def invalid_input(_, exc: RequestValidationError):
    problems = [f"{'.'.join(str(p) for p in e['loc'][1:]) or 'request'}: {e['msg']}"
                for e in exc.errors()]
    return JSONResponse({"detail": "; ".join(problems)}, status_code=422)


@app.exception_handler(BotoCoreError)
@app.exception_handler(ClientError)
def pipeline_unreachable(_, exc: Exception):
    print(f"pipeline storage error: {exc!r}")
    return JSONResponse({"detail": "The pipeline's tables and files can't be read right now."},
                        status_code=503)


# ---------- auth ----------

def _token(username: str) -> str:
    sig = hmac.new(SECRET, username.encode(), hashlib.sha256).hexdigest()
    return f"{username}.{sig}"


def _valid(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    return hmac.compare_digest(token.encode(), _token(token.rsplit(".", 1)[0]).encode())


def require_auth(session: str | None = Cookie(None)):
    if not _valid(session):
        raise HTTPException(status_code=401, detail="not authenticated")


class LoginRequest(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(req: LoginRequest, response: Response):
    if not (hmac.compare_digest(req.username.encode(), USER.encode())
            and hmac.compare_digest(req.password.encode(), PASSWORD.encode())):
        raise HTTPException(status_code=401, detail="invalid credentials")
    response.set_cookie("session", _token(req.username), httponly=True,
                        samesite="lax", max_age=86400)
    return {"ok": True, "user": req.username}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie("session")
    return {"ok": True}


# ---------- data access (scan cache) ----------

def _plain(obj):
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    if isinstance(obj, Decimal):
        return float(obj) if obj % 1 else int(obj)
    return obj


_cache: dict[str, tuple[float, list]] = {}


def _scan(table_name: str) -> list[dict]:
    items, kwargs = [], {"ConsistentRead": True}
    while True:
        page = ddb.Table(table_name).scan(**kwargs)
        items.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            return [_plain(i) for i in items]
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _cached_scan(table_name: str) -> list[dict]:
    now = time.time()
    hit = _cache.get(table_name)
    if hit and now - hit[0] < CACHE_TTL_S:
        return hit[1]
    items = _scan(table_name)
    _cache[table_name] = (now, items)
    return items


def _s3_bytes(key: str, **kwargs) -> bytes | None:
    try:
        return s3.get_object(Bucket=BUCKET, Key=key, **kwargs)["Body"].read()
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "InvalidRange"):
            return None
        raise


def _s3_text(key: str, **kwargs) -> str | None:
    body = _s3_bytes(key, **kwargs)
    return None if body is None else body.decode("utf-8", "replace")


def _stage(item: dict) -> str:
    if item.get("needs_review") or item.get("outcome") == "needs_review":
        return "needs_review"
    if item.get("outcome") in ("matched", "no_match"):
        return item["outcome"]
    return "not_matched_yet"


def _last_answer(question: str | None, about: str | None, decision: dict | None) -> dict | None:
    """Find the newest answer to the question a row asks now, and whether it still fits."""
    for answer in [decision, *reversed(decision.get("previous") or [])] if question and decision else []:
        if answer.get("question") == question:
            return {"decision": answer.get("decision"), "price_gbp": answer.get("price_gbp"),
                    "outdated": answer.get("about") != about}
    return None


def _row(item: dict, decision: dict | None) -> dict:
    """Turn one product, joined with its result, into the shape the pages use."""
    stage = _stage(item)
    verdict = item["verdict"] if stage == "matched" and item.get("verdict") in VERDICTS else None
    supplier, _, item_number = item["product_id"].partition("#")
    shop = item.get("shop_product")
    question = about = None
    if stage == "needs_review":
        question = "price" if item.get("needs_review") else "match"
        about = supplier_price(item) if question == "price" else (shop or {}).get("id")
    answer = _last_answer(question, about, decision)
    answered = answer and answer["decision"] != "not_sure" and not answer["outdated"]
    cost, landed, weight = (item.get(k) for k in ("unit_cost_gbp", "landed_cost_gbp", "weight_kg"))
    shipping = tax = None
    if None not in (cost, landed, weight):
        shipping = weight * config.load("costs")["shipping"]["sea_freight_gbp_per_kg"]
        tax = landed - cost - shipping
    price = item.get("amazon_price_gbp") if verdict else None
    original_file = item.get("original_file") or ""
    return {
        "product_id": item["product_id"],
        "item_number": item_number,
        "name": item.get("name") or item["product_id"],
        "supplier": item.get("supplier") or supplier,
        "source": item.get("source"),
        "stage": stage,
        "end": verdict or {"needs_review": "WAITING", "no_match": "NO_MATCH"}.get(stage, "NO_RESULT"),
        "shop_product": shop,
        "match_reason": item.get("match_reason"),
        "question": question,
        "about": about,
        "open": bool(question and not answered),
        "answer": answer,
        "cost": cost,
        "cost_original": item.get("unit_cost_original"),
        "currency": item.get("currency_original"),
        "shipping": shipping,
        "tax": tax,
        "price": price,
        "fees": item.get("total_fees_gbp") if verdict else None,
        "allowances": item.get("allowances_gbp") if verdict else None,
        "profit": item.get("profit_gbp") if verdict else None,
        "margin": item.get("margin_pct") if verdict else None,
        "reason": item.get("verdict_reason") if verdict else None,
        "original_file": original_file if "://" in original_file else os.path.basename(original_file),
        "original_row": item.get("original_row"),
        "has_scan": _scan_key(item) is not None,
        "scored_at": item.get("scored_at"),
        "decision": decision and {k: decision.get(k) for k in ("decision", "price_gbp", "decided_at")},
        "pending": item.get("decided_at") != (decision or {}).get("decided_at"),
    }


def _rows() -> list[dict]:
    items = {p["product_id"]: p for p in _cached_scan("products")}
    decisions = {d["product_id"]: d for d in _scan("decisions")}
    if any(result.get("decided_at") != decisions.get(result["product_id"], {}).get("decided_at")
           for result in _cached_scan("profitability")):
        _cache.pop("profitability", None)
    for result in _cached_scan("profitability"):
        items[result["product_id"]] = {**items.get(result["product_id"], {}), **result}
    offers = defaultdict(list)
    for item in items.values():
        if _stage(item) == "matched":
            offers[item["shop_product"]["id"]].append(
                {k: item[k] for k in ("product_id", "supplier", "unit_cost_gbp", "landed_cost_gbp")})
    for same_product in offers.values():
        same_product.sort(key=lambda offer: offer["landed_cost_gbp"])
    rows = [_row(item, decisions.get(key)) for key, item in items.items()]
    for row in rows:
        row["offers"] = offers[row["shop_product"]["id"]] if row["stage"] == "matched" else []
    return rows


def _latest_runs() -> list[dict]:
    """The newest run of each file, so a list that is sent again isn't counted twice."""
    latest = {}
    for run in sorted(_cached_scan("runs"), key=lambda r: r["finished_at"]):
        sent_at = r"/\d{4}-\d{2}-\d{2}(?=/)|(?<!\d)\d{6}(?!\d)"
        latest[run["source"], re.sub(sent_at, "", run["key"])] = run
    return list(latest.values())


def _sources(rows: list[dict], runs: list[dict]) -> list[dict]:
    accepted = Counter(r["source"] for r in rows)
    rejected = Counter()
    for run in runs:
        rejected[run["source"]] += run["rejected"]
    known = [s for s in SOURCES if s in accepted or s in rejected]
    other = sorted({*accepted, *rejected} - {*SOURCES}, key=str)
    return [{"id": str(s), "label": SOURCES.get(s, str(s)),
             "accepted": accepted[s], "rejected": rejected[s]} for s in known + other]


# ---------- endpoints ----------

@app.get("/api/overview", dependencies=[Depends(require_auth)])
def overview():
    rows, runs = _rows(), _latest_runs()
    sources = _sources(rows, runs)
    flow = Counter((r["stage"], r["end"]) for r in rows)
    buys = sorted((r for r in rows if r["end"] == "BUY"), key=lambda r: -(r["profit"] or 0))
    rejected = sum(s["rejected"] for s in sources)
    return {
        "sent": len(rows) + rejected,
        "accepted": len(rows),
        "rejected": rejected,
        "sources": sources,
        "flow": [{"stage": stage, "end": end, "count": n} for (stage, end), n in flow.items()],
        "to_review": sum(r["open"] for r in rows),
        "pending": sum(r["pending"] for r in rows),
        "best_buys": buys[:5],
        "updated_at": max([r["scored_at"] or "" for r in rows]
                          + [r["finished_at"] for r in runs], default="") or None,
    }


@app.get("/api/products", dependencies=[Depends(require_auth)])
def products():
    rows = _rows()
    return {"items": rows, "sources": _sources(rows, [])}


def _differences(text: str, other: str) -> list[list]:
    """Split text into [piece, differs] pairs, comparing each word with its closest in other."""
    others = other.lower().split()
    pieces = []
    for word in re.findall(r"\s+|\S+", text):
        low = word.lower()
        if low in others or not any(c.isalnum() for c in word):
            pieces.append([word, False])
            continue
        matches = [SequenceMatcher(None, low, o, autojunk=False) for o in others]
        best = max(matches, key=lambda m: m.ratio(), default=None)
        if best is None or best.ratio() < 0.6:
            pieces.append([word, True])
            continue
        steps = best.get_opcodes()
        for i, (op, a, b, _, _) in enumerate(steps):
            stray = b - a == 1 and 0 < i < len(steps) - 1
            if a < b:
                pieces.append([word[a:b], op != "equal" or stray])
    return pieces


@app.get("/api/review", dependencies=[Depends(require_auth)])
def review():
    rows = _rows()
    for r in rows:
        if r["question"] == "match" and r["shop_product"]:
            r["name_marks"] = _differences(r["name"], r["shop_product"]["name"])
            r["shop_marks"] = _differences(r["shop_product"]["name"], r["name"])
    waiting = sorted((r for r in rows if r["open"]), key=lambda r: (r["answer"] is not None, r["product_id"]))
    decided = [r for r in rows if r["decision"]]
    return {
        "items": waiting,
        "decided": sorted(decided, key=lambda r: r["decision"]["decided_at"] or "", reverse=True),
        "matching_started": any(r["stage"] != "not_matched_yet" for r in rows),
    }


class UndoRequest(BaseModel):
    product_id: str = Field(min_length=1, max_length=2048)


class DecisionRequest(UndoRequest):
    about: str | None = None
    decision: Literal["same", "different", "not_sure", "price"]
    price_gbp: float | None = Field(None, strict=True, ge=0.01, le=1_000_000, allow_inf_nan=False)


_decision_lock = threading.Lock()


@app.post("/api/decisions", dependencies=[Depends(require_auth)])
def decide(req: DecisionRequest):
    if (req.decision == "price") != (req.price_gbp is not None):
        raise HTTPException(422, "price_gbp: send a price with a price decision, and only then")
    key = {"product_id": req.product_id}
    _cache.clear()
    row = next((r for r in _rows() if r["product_id"] == req.product_id), None)
    if not row:
        raise HTTPException(404, f"There is no product {req.product_id!r}. Nothing was saved.")
    if not row["question"]:
        raise HTTPException(422, "decision: this product isn't waiting for review. Nothing was saved.")
    allowed = ANSWERS[row["question"]]
    if req.decision not in allowed:
        raise HTTPException(422, f"decision: this product needs a {row['question']} decision, "
                                 f"which is one of: {', '.join(allowed)}. Nothing was saved.")
    if req.about not in (None, row["about"]):
        raise HTTPException(409, "This product changed while you were looking at it. Nothing was saved.")
    choice = {"decision": req.decision, "question": row["question"], "about": row["about"]}
    if req.price_gbp is not None:
        choice["price_gbp"] = Decimal(str(req.price_gbp))
    table = ddb.Table("decisions")
    with _decision_lock:
        current = table.get_item(Key=key, ConsistentRead=True).get("Item")
        if current and {k: current[k] for k in ("decision", "question", "about", "price_gbp")
                        if k in current} == choice:
            return {"ok": True}
        earlier = []
        if current:
            earlier = [*current.get("previous", []),
                       {k: v for k, v in current.items() if k not in ("product_id", "previous")}]
        table.put_item(Item={
            **key, **choice, "previous": earlier,
            "decided_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        })
    return {"ok": True}


@app.post("/api/decisions/undo", dependencies=[Depends(require_auth)])
def undo(req: UndoRequest):
    key = {"product_id": req.product_id}
    table = ddb.Table("decisions")
    with _decision_lock:
        current = table.get_item(Key=key, ConsistentRead=True).get("Item")
        if not current:
            raise HTTPException(404, f"There is no decision to undo for {req.product_id!r}.")
        if current.get("previous"):
            *earlier, last = current["previous"]
            table.put_item(Item={**key, **last, "previous": earlier})
        else:
            table.delete_item(Key=key)
    return {"ok": True}


def _original_key(source: str, row: dict) -> str | None:
    """Return the S3 key of the original a row came from, if it is one of its source's originals."""
    key = row.get("original_file") or ""
    return key if key.startswith(f"originals/{source}/") and ".." not in key.split("/") else None


def _scan_key(item: dict) -> str | None:
    key = item.get("source") == "email_scan" and _original_key("email_scan", item)
    return key if key and key.lower().endswith(".pdf") else None


@app.get("/api/scan", dependencies=[Depends(require_auth)])
def scan_file(product_id: str):
    item = ddb.Table("products").get_item(Key={"product_id": product_id}).get("Item")
    key = item and _scan_key(item)
    scan = key and _s3_bytes(key)
    if not scan:
        raise HTTPException(404, "There is no scan for this product.")
    return Response(scan, media_type="application/pdf", headers={"Content-Disposition": "inline"})


@app.get("/api/sources", dependencies=[Depends(require_auth)])
def sources():
    rows, runs = _rows(), _latest_runs()
    found = _sources(rows, runs)
    for s in found:
        mine = [r for r in rows if str(r["source"]) == s["id"]]
        s["suppliers"] = sorted({r["supplier"] for r in mine})
        s["files"] = sorted({r["original_file"] for r in mine if r["original_file"]})
        s["last_received"] = max((r["finished_at"] for r in runs if r["source"] == s["id"]), default=None)
    failed = 0
    for queue in ("ingest-dlq", "profitability-dlq"):
        url = sqs.get_queue_url(QueueName=queue)["QueueUrl"]
        attrs = sqs.get_queue_attributes(
            QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"])
        failed += int(attrs["Attributes"]["ApproximateNumberOfMessages"])
    return {"sources": found, "failed_messages": failed}


def _first_row(source: str) -> dict | None:
    """Return the first row of the newest file from a source, in the shared format."""
    runs = [r for r in _latest_runs() if r["source"] == source]
    if not runs:
        return None
    text = _s3_text(max(runs, key=lambda r: r["finished_at"])["key"], Range="bytes=0-9999") or ""
    try:
        return next(csv.DictReader(io.StringIO(text, newline="")), None)
    except csv.Error:
        return None


def _original_sample(source: str, row: dict) -> dict:
    """Show the start of the file a row came from, as the supplier wrote it."""
    key = _original_key(source, row)
    content = key and _s3_bytes(key)
    if not content:
        return {"kind": "problem", "file": os.path.basename(row.get("original_file") or "")}
    sample = {"file": os.path.basename(key)}
    extension = os.path.splitext(key)[1].lower()
    try:
        if extension == ".pdf":
            return {**sample, "kind": "page"}
        if extension == ".xlsx":
            sheet = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True).worksheets[0]
            rows = sheet.iter_rows(max_row=SAMPLE_LINES, values_only=True)
            return {**sample, "kind": "table",
                    "rows": [["" if cell is None else str(cell) for cell in cells[:8]] for cells in rows]}
        text = content.decode("utf-8-sig")
        if extension == ".json":
            item = json.loads(text)["items"][int(row["original_row"]) - 1]
            text = json.dumps(item, indent=2, ensure_ascii=False)
            return {**sample, "kind": "text", "lines": text.splitlines()}
        lines = text.splitlines()
        first = next(i for i, line in enumerate(lines) if row["item_number"] in line)
        start = max(0, first - 2)
        return {**sample, "kind": "text", "lines": lines[start:start + SAMPLE_LINES]}
    except Exception as exc:
        print(f"original sample error in {key}: {exc!r}")
        return {**sample, "kind": "problem"}


_pdf_lock = threading.Lock()


@app.get("/api/sources/{source}/page", dependencies=[Depends(require_auth)])
def first_page(source: str):
    """Draw the first page of the PDF that a source sent last."""
    key = _original_key(source, _first_row(source) or {})
    content = key and key.lower().endswith(".pdf") and _s3_bytes(key)
    if not content:
        raise HTTPException(404, "There is no PDF from this supplier.")
    image = io.BytesIO()
    try:
        with _pdf_lock, pypdfium2.PdfDocument(content) as pdf:
            pdf[0].render(scale=1.5).to_pil().save(image, "PNG")
    except pypdfium2.PdfiumError as exc:
        print(f"page image error in {key}: {exc!r}")
        raise HTTPException(422, "This PDF can't be shown.") from None
    return Response(image.getvalue(), media_type="image/png")


@app.get("/api/sources/{source}", dependencies=[Depends(require_auth)])
def source_detail(source: str):
    runs = sorted((r for r in _latest_runs() if r["source"] == source),
                  key=lambda r: r["finished_at"], reverse=True)
    shared, rejects, missing = _first_row(source), [], 0
    for run in runs:
        if not run["rejected"]:
            continue
        text = _s3_text(f"rejected/{run['key'].replace('/', '_')}.jsonl")
        if text is None:
            missing += run["rejected"]
            continue
        for line in text.splitlines():
            reject = json.loads(line)
            row = reject["row"]
            rejects.append({"name": row.get("name") or row.get("item_number") or "Unnamed row",
                            "row": row.get("original_row"), "reason": reject["reason"]})
    return {"original": shared and _original_sample(source, shared), "shared": shared, "rejects": rejects[:MAX_REJECTS],
            "rejected": len(rejects) + missing, "unexplained": missing}


def _rate(name: str, correct: int, total: int) -> dict:
    if type(correct) is not int or type(total) is not int or not 0 <= correct <= total:
        raise ValueError(f"{name}: {correct!r} of {total!r}")
    return {"name": name, "correct": correct, "total": total}


def _matching_accuracy(m: dict) -> dict:
    if not isinstance(m["part"], str):
        raise ValueError(f"part: {m['part']!r}")
    return {
        "part": m["part"],
        "products": m["products"],
        "rates": [
            _rate("automatic_matches_right", m["automatic_matches_right"], m["automatic_matches"]),
            _rate("matches_found", m["matches_found"], m["products_with_a_match"]),
            _rate("sent_to_a_person", m["sent_to_a_person"], m["products"]),
        ],
    }


def _scan_accuracy(scans: dict) -> list[dict]:
    readers = []
    for name, result in scans.items():
        reader = {"name": name, "error": None, "fields": [], "seconds_per_page": None}
        if "error" in result:
            reader["error"] = str(result["error"])
        else:
            seconds = float(result["seconds_per_page"])
            if not 0 <= seconds < float("inf"):
                raise ValueError(f"seconds_per_page: {seconds!r}")
            reader["seconds_per_page"] = seconds
            reader["fields"] = [_rate(field, n["correct"], n["total"])
                                for field, n in result["fields"].items()]
        readers.append(reader)
    return readers


@app.get("/api/accuracy", dependencies=[Depends(require_auth)])
def accuracy():
    """Read the accuracy report. An unmeasured part is null, and an unreadable one is in problems."""
    parts = {"matching": _matching_accuracy, "scans": _scan_accuracy}
    file = os.path.relpath(ACCURACY_FILE, ROOT)
    body = {**dict.fromkeys(parts), "problems": {}}
    try:
        with open(ACCURACY_FILE, encoding="utf-8") as f:
            report = json.load(f)
        if not isinstance(report, dict):
            raise ValueError("not an object")
    except FileNotFoundError:
        return body
    except (OSError, ValueError) as exc:
        print(f"accuracy report error: {exc!r}")
        body["problems"] = dict.fromkeys(parts, f"{file} can't be read.")
        return body
    for name, read in parts.items():
        if report.get(name) is None:
            continue
        try:
            body[name] = read(report[name])
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            print(f"accuracy report error in {name}: {exc!r}")
            body["problems"][name] = (
                f'The "{name}" part of {file} isn\'t in the expected format.')
    return body
