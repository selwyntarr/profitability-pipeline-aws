"""Polls the supplier API (paginated, API-key auth) and lands CSVs in S3.

Triggered by an EventBridge 5-minute schedule and by `make run-source-api`.
Uploads nothing until every page has been read, then keeps each page as it
arrived under originals/. Emits chunked CSVs (CHUNK_ROWS per file) so large
pulls fan out to many parallel ingest Lambda invocations downstream.
"""

import csv
import http.client
import io
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone

import boto3

from pipeline_shared.normalize import COLUMNS

BUCKET = os.environ["RAW_BUCKET"]
API_URL = os.environ.get("SUPPLIER_API_URL", "http://profit-supplier-api:8000")
API_KEY = os.environ.get("SUPPLIER_API_KEY", "demo-supplier-key")
CHUNK_ROWS = int(os.environ.get("CHUNK_ROWS", "5000"))
PAGE_SIZE = 100
ATTEMPTS = 3

s3 = boto3.client("s3")


def _fetch_page(page: int, run_id: str, retried: list[str]) -> bytes:
    req = urllib.request.Request(
        f"{API_URL}/products?page={page}&page_size={PAGE_SIZE}",
        headers={"X-API-Key": API_KEY, "X-Run-Id": run_id},
    )
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.read()
        except (OSError, http.client.HTTPException) as exc:
            refused = isinstance(exc, urllib.error.HTTPError) and exc.code < 500 and exc.code != 429
            if refused or attempt == ATTEMPTS:
                raise RuntimeError(
                    f"supplier API page {page} failed, attempt {attempt} of {ATTEMPTS}: {exc}") from exc
            retried.append(f"page {page}: {exc}")
            time.sleep(attempt)


def _put_chunk(rows: list[dict], date: str, ts: str, chunk_no: int) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS)
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c) if row.get(c) is not None else "" for c in COLUMNS})
    key = f"api/{date}/products_{ts}_{chunk_no:04d}.csv"
    s3.put_object(Bucket=BUCKET, Key=key, Body=buf.getvalue().encode("utf-8"))
    return key


def handler(event, context):
    now = datetime.now(timezone.utc)
    date, ts = now.strftime("%Y-%m-%d"), now.strftime("%H%M%S")
    run_id, originals, rows, retried = uuid.uuid4().hex, {}, [], []
    has_more = True
    while has_more:
        page = len(originals) + 1
        body = _fetch_page(page, run_id, retried)
        data = json.loads(body)
        original = f"originals/api/{date}/{ts}_page_{page:04d}.json"
        originals[original] = body
        rows += [{**item, "original_file": original, "original_row": position}
                 for position, item in enumerate(data["items"], 1)]
        has_more = data["has_more"]
    if not rows or len(rows) != data["total"]:
        raise RuntimeError(f"supplier API sent {len(rows)} products and reported {data['total']}")

    for key, body in originals.items():
        s3.put_object(Bucket=BUCKET, Key=key, Body=body)
    keys = [_put_chunk(rows[start : start + CHUNK_ROWS], date, ts, chunk_no)
            for chunk_no, start in enumerate(range(0, len(rows), CHUNK_ROWS))]
    print(json.dumps({"pulled": len(rows), "chunks": len(keys), "retried": retried}))
    return {"pulled": len(rows), "retried": retried, "keys": keys}
