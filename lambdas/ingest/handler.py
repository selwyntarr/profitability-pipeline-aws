"""Ingest Lambda: S3 ObjectCreated → parse by source prefix → normalize →
batch-upsert DynamoDB `products`; bad rows land in rejected/ with reasons;
a run summary lands in the `runs` table for the Pipeline page."""

import json
import os
import urllib.parse
from datetime import datetime, timezone
from decimal import Decimal

import boto3

from pipeline_shared import normalize

RAW_BUCKET = os.environ["RAW_BUCKET"]
PRODUCTS_TABLE = os.environ.get("PRODUCTS_TABLE", "products")
RUNS_TABLE = os.environ.get("RUNS_TABLE", "runs")

s3 = boto3.client("s3")
ddb = boto3.resource("dynamodb")
products = ddb.Table(PRODUCTS_TABLE)
runs = ddb.Table(RUNS_TABLE)


def _to_item(record) -> dict:
    item = record.to_item()
    return {
        k: (Decimal(str(v)) if isinstance(v, float) else v)
        for k, v in item.items()
        if v is not None
    }


def _process_object(bucket: str, key: str) -> dict:
    source = key.split("/", 1)[0]
    body = s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8", "replace")
    records, rejects = normalize.parse(source, body)

    with products.batch_writer(overwrite_by_pkeys=["product_id"]) as batch:
        for rec in records:
            batch.put_item(Item=_to_item(rec))

    if rejects:
        reject_key = f"rejected/{key.replace('/', '_')}.jsonl"
        lines = "\n".join(json.dumps(r.to_record(), default=str) for r in rejects)
        s3.put_object(Bucket=bucket, Key=reject_key, Body=lines.encode("utf-8"))

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    runs.put_item(Item={
        "run_id": f"{source}#{now}#{key.rsplit('/', 1)[-1]}",
        "source": source,
        "key": key,
        "rows_in": len(records) + len(rejects),
        "accepted": len(records),
        "rejected": len(rejects),
        "finished_at": now,
    })
    return {"key": key, "accepted": len(records), "rejected": len(rejects)}


def handler(event, context):
    results = []
    for rec in event.get("Records", []):
        bucket = rec["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(rec["s3"]["object"]["key"])
        if key.startswith("rejected/"):
            continue
        results.append(_process_object(bucket, key))
    print(json.dumps(results))
    return {"processed": results}
