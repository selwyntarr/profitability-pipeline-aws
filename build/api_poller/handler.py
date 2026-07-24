"""Polls the supplier API (paginated, API-key auth) and lands CSVs in S3.

Triggered by an EventBridge 5-minute schedule and by `make run-source-api`.
Emits chunked CSVs (CHUNK_ROWS per file) so large pulls fan out to many
parallel ingest Lambda invocations downstream.
"""

import csv
import io
import json
import os
import urllib.request
from datetime import datetime, timezone

import boto3

BUCKET = os.environ["RAW_BUCKET"]
API_URL = os.environ.get("SUPPLIER_API_URL", "http://profit-supplier-api:8000")
API_KEY = os.environ.get("SUPPLIER_API_KEY", "demo-supplier-key")
CHUNK_ROWS = int(os.environ.get("CHUNK_ROWS", "5000"))
COLUMNS = ["sku", "ean", "name", "brand", "unit_cost_usd", "weight_g", "moq", "category"]

s3 = boto3.client("s3")


def _fetch_page(page: int) -> dict:
    req = urllib.request.Request(
        f"{API_URL}/products?page={page}&page_size=500",
        headers={"X-API-Key": API_KEY},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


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
    keys, chunk, chunk_no, total = [], [], 0, 0
    page = 1
    while True:
        data = _fetch_page(page)
        chunk.extend(data["items"])
        total += len(data["items"])
        while len(chunk) >= CHUNK_ROWS:
            keys.append(_put_chunk(chunk[:CHUNK_ROWS], date, ts, chunk_no))
            chunk, chunk_no = chunk[CHUNK_ROWS:], chunk_no + 1
        if not data["has_more"]:
            break
        page += 1
    if chunk:
        keys.append(_put_chunk(chunk, date, ts, chunk_no))
    print(json.dumps({"pulled": total, "chunks": len(keys)}))
    return {"pulled": total, "keys": keys}
