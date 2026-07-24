"""Dashboard API: read-only reporting layer over the DynamoDB tables.

- Simple demo auth: one configured user, signed session cookie, all /api
  routes protected (no user system — enough to demo the flow).
- Comprehensive server-side search/filter/sort/pagination over results.
- Freshness endpoint data on every summary payload.
"""

import hashlib
import hmac
import os
import time
from collections import Counter, defaultdict
from decimal import Decimal

import boto3
from fastapi import Cookie, Depends, FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

ENDPOINT = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")
USER = os.environ.get("DASHBOARD_USER", "demo")
PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "demo123")
SECRET = os.environ.get("DASHBOARD_SECRET", "change-me-session-secret").encode()
CACHE_TTL_S = 15

app = FastAPI(title="profitability-dashboard-api")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

ddb = boto3.resource("dynamodb", endpoint_url=ENDPOINT,
                     region_name=os.environ.get("AWS_DEFAULT_REGION", "eu-west-2"))
sqs = boto3.client("sqs", endpoint_url=ENDPOINT,
                   region_name=os.environ.get("AWS_DEFAULT_REGION", "eu-west-2"))


# ---------- auth ----------

def _token(username: str) -> str:
    sig = hmac.new(SECRET, username.encode(), hashlib.sha256).hexdigest()
    return f"{username}.{sig}"


def _valid(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    username, sig = token.rsplit(".", 1)
    return hmac.compare_digest(
        sig, hmac.new(SECRET, username.encode(), hashlib.sha256).hexdigest())


def require_auth(session: str | None = Cookie(None)):
    if not _valid(session):
        raise HTTPException(status_code=401, detail="not authenticated")


class LoginRequest(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(req: LoginRequest, response: Response):
    if not (hmac.compare_digest(req.username, USER)
            and hmac.compare_digest(req.password, PASSWORD)):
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
    now = time.time()
    hit = _cache.get(table_name)
    if hit and now - hit[0] < CACHE_TTL_S:
        return hit[1]
    table = ddb.Table(table_name)
    items, kwargs = [], {}
    while True:
        page = table.scan(**kwargs)
        items.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    items = [_plain(i) for i in items]
    _cache[table_name] = (now, items)
    return items


# ---------- endpoints ----------

@app.get("/api/summary", dependencies=[Depends(require_auth)])
def summary():
    results = _scan("profitability")
    runs = _scan("runs")
    verdicts = Counter(r["verdict"] for r in results)
    scored = [r for r in results if r["verdict"] != "NO_DATA"]
    profitable = [r for r in results if r["verdict"] in ("BUY", "WATCH")]
    buys = sorted((r for r in results if r["verdict"] == "BUY"),
                  key=lambda r: -(r.get("est_monthly_profit_gbp") or 0))
    by_source = Counter(r["source"] for r in results)
    return {
        "total_scored": len(results),
        "verdicts": dict(verdicts),
        "by_source": dict(by_source),
        "pct_profitable": round(len(profitable) / len(scored), 4) if scored else 0,
        "best_margin": max((r.get("margin_pct") or 0 for r in results), default=0),
        "capital_top10_gbp": round(sum(r.get("capital_required_gbp") or 0 for r in buys[:10]), 2),
        "top_opportunities": buys[:5],
        "last_scored_at": max((r.get("scored_at") or "" for r in results), default=None),
        "last_ingested_at": max((r.get("finished_at") or "" for r in runs), default=None),
    }


@app.get("/api/products", dependencies=[Depends(require_auth)])
def products(
    q: str | None = None,
    verdict: list[str] = Query(default=[]),
    source: list[str] = Query(default=[]),
    supplier: str | None = None,
    margin_min: float | None = None,
    roi_min: float | None = None,
    price_min: float | None = None,
    price_max: float | None = None,
    sales_min: int | None = None,
    include_restricted: bool = True,
    sort: str = "margin_pct",
    order: str = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    items = _scan("profitability")
    if q:
        needle = q.lower()
        items = [r for r in items if needle in r.get("name", "").lower()
                 or needle in r.get("ean", "").lower()
                 or needle in r.get("supplier", "").lower()]
    if verdict:
        items = [r for r in items if r["verdict"] in verdict]
    if source:
        items = [r for r in items if r["source"] in source]
    if supplier:
        items = [r for r in items if r["supplier"] == supplier]
    if margin_min is not None:
        items = [r for r in items if (r.get("margin_pct") or -9) >= margin_min]
    if roi_min is not None:
        items = [r for r in items if (r.get("roi_pct") or -9) >= roi_min]
    if price_min is not None:
        items = [r for r in items if (r.get("amazon_price_gbp") or 0) >= price_min]
    if price_max is not None:
        items = [r for r in items if (r.get("amazon_price_gbp") or 1e9) <= price_max]
    if sales_min is not None:
        items = [r for r in items if (r.get("est_monthly_sales") or 0) >= sales_min]
    if not include_restricted:
        items = [r for r in items if not r.get("restricted")]

    reverse = order != "asc"
    items.sort(key=lambda r: (r.get(sort) is None, r.get(sort) or 0), reverse=reverse)
    total = len(items)
    start = (page - 1) * page_size
    return {"total": total, "page": page, "page_size": page_size,
            "items": items[start : start + page_size]}


@app.get("/api/products/{ean}", dependencies=[Depends(require_auth)])
def product_detail(ean: str):
    item = ddb.Table("profitability").get_item(Key={"ean": ean}).get("Item")
    if not item:
        raise HTTPException(status_code=404, detail="not found")
    return _plain(item)


@app.get("/api/pipeline", dependencies=[Depends(require_auth)])
def pipeline():
    runs = _scan("runs")
    by_source: dict[str, dict] = defaultdict(
        lambda: {"files": 0, "rows_in": 0, "accepted": 0, "rejected": 0, "last_run": None})
    for r in runs:
        s = by_source[r["source"]]
        s["files"] += 1
        s["rows_in"] += r["rows_in"]
        s["accepted"] += r["accepted"]
        s["rejected"] += r["rejected"]
        s["last_run"] = max(s["last_run"] or "", r["finished_at"])
    dlq = {}
    for queue in ("ingest-dlq", "profitability-dlq"):
        try:
            url = sqs.get_queue_url(QueueName=queue)["QueueUrl"]
            attrs = sqs.get_queue_attributes(
                QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"])
            dlq[queue] = int(attrs["Attributes"]["ApproximateNumberOfMessages"])
        except Exception:
            dlq[queue] = None
    recent = sorted(runs, key=lambda r: r["finished_at"], reverse=True)[:25]
    return {"sources": dict(by_source), "dlq": dlq, "recent_runs": recent}
