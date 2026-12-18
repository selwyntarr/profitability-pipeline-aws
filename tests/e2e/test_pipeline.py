"""End-to-end test against running LocalStack: send a made-up supplier file and
follow one product to each outcome, then decide one on the Review page.

Run with: make test-e2e   (needs `make up && make deploy` first)
"""

import csv
import io
import os
import time
import uuid

import boto3
import pytest
from fastapi.testclient import TestClient

from dashboard.api import main
from pipeline_shared import normalize

ENDPOINT = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")
REGION = os.environ.get("AWS_DEFAULT_REGION", "eu-west-2")
BUCKET = "raw-supplier-data"
CATALOGUE = "catalogue/shop_catalogue.csv"
SUPPLIER = "E2E-Supplier"
RUN = uuid.uuid4().hex[:8]
SHOP = [
    {"shop_id": "E2E-1", "name": "Zorvexa Kettle - ZVK900", "price": "80.00", "currency": "USD"},
    {"shop_id": "E2E-2", "name": "Zorvexa Toaster - ZVT700", "price": "", "currency": ""},
    {"shop_id": "E2E-3", "name": "Zorvexa Fan In Black - ZVF500", "price": "90.00", "currency": "USD"},
]
OFFERS = {
    "matched": ("Zorvexa Kettle - ZVK900", "4.75", "false"),
    "no-shop-price": ("Zorvexa Toaster - ZVT700", "4.75", "false"),
    "unsure": ("Zorvexa Fan In White - ZVF500", "4.75", "false"),
    "no-match": ("Quillon Garden Chair - QGC77", "4.75", "false"),
    "price-to-check": ("Zorvexa Kettle - ZVK900", "4.75", "true"),
    "broken": ("Zorvexa Kettle - ZVK900", "", "false"),
}

s3 = boto3.client("s3", endpoint_url=ENDPOINT, region_name=REGION)
ddb = boto3.resource("dynamodb", endpoint_url=ENDPOINT, region_name=REGION)


def _csv(columns, rows):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, columns)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode()


def _product_id(name):
    return f"{SUPPLIER}#{RUN}-{name}"


def _result(name):
    return ddb.Table("profitability").get_item(Key={"product_id": _product_id(name)}).get("Item")


def _state(name):
    result = _result(name) or {}
    return result.get("outcome"), result.get("needs_review"), result.get("verdict")


def _wait_for(fn, timeout_s=90, interval_s=1):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        result = fn()
        if result:
            return result
        time.sleep(interval_s)
    return None


@pytest.fixture(scope="module")
def sent():
    """Add made-up products to the stored catalogue, send the file, then clean both up."""
    try:
        s3.head_bucket(Bucket=BUCKET)
    except Exception:
        pytest.skip("LocalStack not running or infra not deployed")
    original = s3.get_object(Bucket=BUCKET, Key=CATALOGUE)["Body"].read()
    reader = csv.DictReader(io.StringIO(original.decode(), newline=""))
    rows = [*reader, *({"brand": "Zorvexa", "description": "", **row} for row in SHOP)]
    key = f"email/e2e/{RUN}.csv"
    reject_key = f"rejected/{key.replace('/', '_')}.jsonl"
    s3.put_object(Bucket=BUCKET, Key=CATALOGUE, Body=_csv(reader.fieldnames, rows))
    try:
        s3.put_object(Bucket=BUCKET, Key=key, Body=_csv(normalize.COLUMNS, [{
            "supplier": SUPPLIER, "source": "email", "item_number": f"{RUN}-{item}", "name": name,
            "brand": "Zorvexa", "price": price, "currency": "USD", "weight_kg": "0.42", "order_size": "10",
            "original_file": "e2e.csv", "original_row": i, "needs_review": needs_review,
        } for i, (item, (name, price, needs_review)) in enumerate(OFFERS.items(), 1)]))
        yield reject_key
    finally:
        s3.put_object(Bucket=BUCKET, Key=CATALOGUE, Body=original)
        for table in ("products", "decisions", "profitability"):
            if table == "profitability":
                time.sleep(5)
            for item in OFFERS:
                ddb.Table(table).delete_item(Key={"product_id": _product_id(item)})
        runs = ddb.Table("runs")
        for run in main._scan("runs"):
            if run["key"] == key:
                runs.delete_item(Key={"run_id": run["run_id"]})
        for stored in (key, reject_key):
            s3.delete_object(Bucket=BUCKET, Key=stored)


@pytest.mark.parametrize("name, outcome, needs_review, verdicts", [
    ("matched", "matched", False, ("BUY", "WATCH", "SKIP", "NO_DATA")),
    ("no-shop-price", "matched", False, ("NO_DATA",)),
    ("unsure", "needs_review", False, (None,)),
    ("no-match", "no_match", False, (None,)),
    ("price-to-check", "matched", True, (None,)),
])
def test_each_kind_of_product_reaches_its_outcome(sent, name, outcome, needs_review, verdicts):
    result = _wait_for(lambda: _result(name))
    assert result, "the product has no result"
    assert (result["outcome"], result["needs_review"]) == (outcome, needs_review)
    assert result.get("verdict") in verdicts
    product = ddb.Table("products").get_item(Key={"product_id": _product_id(name)})["Item"]
    assert float(product["unit_cost_gbp"]) == pytest.approx(4.75 * 0.79, abs=0.01)
    assert result["landed_cost_gbp"] > result["unit_cost_gbp"]


def test_a_row_without_a_price_is_rejected_with_a_reason(sent):
    def rejects():
        try:
            return s3.get_object(Bucket=BUCKET, Key=sent)["Body"].read().decode()
        except s3.exceptions.NoSuchKey:
            return None
    assert "missing price" in (_wait_for(rejects) or "")
    assert _result("broken") is None


def test_a_decision_scores_the_product_and_undo_takes_it_back(sent):
    waiting = ("needs_review", False, None)
    assert _wait_for(lambda: _state("unsure") == waiting)
    client = TestClient(main.app)
    assert client.post("/api/login", json={"username": main.USER, "password": main.PASSWORD}).is_success
    body = {"product_id": _product_id("unsure")}
    assert client.post("/api/decisions", json={**body, "decision": "same"}).is_success
    assert _wait_for(lambda: _state("unsure")[0] == "matched", 30), "the decision wasn't used"
    assert _state("unsure")[2] in ("BUY", "WATCH", "SKIP", "NO_DATA")
    assert client.post("/api/decisions/undo", json=body).is_success
    assert _wait_for(lambda: _state("unsure") == waiting, 30), "undo wasn't used"
