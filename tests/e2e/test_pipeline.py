"""End-to-end test against running LocalStack: drop a CSV into the raw
bucket and assert it flows through ingest -> products -> profitability.

Run with: make test-e2e   (needs `make up && make deploy` first)
"""

import os
import time
import uuid

import boto3
import pytest

from pipeline_shared import normalize

ENDPOINT = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")
REGION = os.environ.get("AWS_DEFAULT_REGION", "eu-west-2")
BUCKET = "raw-supplier-data"

s3 = boto3.client("s3", endpoint_url=ENDPOINT, region_name=REGION)
ddb = boto3.resource("dynamodb", endpoint_url=ENDPOINT, region_name=REGION)


def _wait_for(fn, timeout_s=60, interval_s=2):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        result = fn()
        if result:
            return result
        time.sleep(interval_s)
    return None


@pytest.fixture(scope="module", autouse=True)
def localstack_running():
    try:
        s3.head_bucket(Bucket=BUCKET)
    except Exception:
        pytest.skip("LocalStack not running or infra not deployed")


def test_csv_flows_to_scored_product():
    item_number = f"E2E-{uuid.uuid4().hex[:12]}"
    row = "E2E-Supplier,email,{},E2E test product,,{},USD,0.42,500,e2e.csv,{},false\n"
    csv_body = (
        ",".join(normalize.COLUMNS) + "\n"
        + row.format(item_number, "4.75", 1)
        + row.format("E2E-BROKEN", "", 2)
    )
    key = f"email/e2e/{uuid.uuid4().hex[:8]}.csv"
    s3.put_object(Bucket=BUCKET, Key=key, Body=csv_body.encode())

    # canonical product appears
    products = ddb.Table("products")
    item = _wait_for(lambda: products.get_item(
        Key={"product_id": f"E2E-Supplier#{item_number}"}).get("Item"))
    assert item, "product was not ingested"
    assert float(item["unit_cost_gbp"]) == pytest.approx(4.75 * 0.79, abs=0.01)

    # reject lands with a reason
    reject_key = f"rejected/{key.replace('/', '_')}.jsonl"
    reject = _wait_for(lambda: _head(reject_key))
    assert reject, "reject file missing"

    # profitability result appears (stream -> enrichment -> score)
    results = ddb.Table("profitability")
    scored = _wait_for(lambda: results.get_item(Key={"product_id": f"E2E-Supplier#{item_number}"}).get("Item"), 90)
    assert scored, "product was not scored"
    assert scored["verdict"] in ("BUY", "WATCH", "SKIP", "NO_DATA")
    if scored["verdict"] != "NO_DATA":
        assert float(scored["landed_cost_gbp"]) > float(item["unit_cost_gbp"])


def _head(key: str):
    try:
        s3.head_object(Bucket=BUCKET, Key=key)
        return True
    except Exception:
        return False
