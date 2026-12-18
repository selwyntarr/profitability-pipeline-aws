"""Profitability Lambda: DynamoDB streams (products and decisions) → match to the
shop's catalogue → apply a person's decision → enrich via mock Keepa + mock
Seller API → score → upsert `profitability`.

A stream record only says which product changed. Its product, decision and last
result are read again, so a late or repeated record can't bring back old data.
A product newly becoming BUY publishes to the new-buy-alerts SNS topic.
"""

import csv
import io
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from botocore.exceptions import ClientError

from pipeline_shared import decisions, profitability
from pipeline_shared.matching import Catalogue

KEEPA_URL = os.environ.get("KEEPA_URL", "http://profit-mock-keepa:8000")
SPAPI_URL = os.environ.get("SPAPI_URL", "http://profit-mock-spapi:8000")
BUCKET = os.environ.get("RAW_BUCKET", "raw-supplier-data")
CATALOGUE_KEY = os.environ.get("CATALOGUE_KEY", "catalogue/shop_catalogue.csv")
TOPIC_ARN = os.environ.get("NEW_BUY_TOPIC_ARN", "")
ATTEMPTS = 5
WORKERS = 8
PRODUCTS = os.environ.get("PRODUCTS_TABLE", "products")
DECISIONS = os.environ.get("DECISIONS_TABLE", "decisions")
RESULTS = os.environ.get("RESULTS_TABLE", "profitability")

ddb = boto3.resource("dynamodb").meta.client
s3 = boto3.client("s3")
sns = boto3.client("sns")
_loaded = {}


def _get_json(url: str):
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def _post_json(url: str, payload: dict):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())


def _plain(obj):
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    if isinstance(obj, Decimal):
        return float(obj) if obj % 1 else int(obj)
    return obj


def _to_ddb(obj):
    if isinstance(obj, dict):
        return {k: _to_ddb(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_to_ddb(v) for v in obj]
    if isinstance(obj, float):
        return Decimal(str(obj))
    return obj


def load_catalogue() -> Catalogue:
    """Return the shop's catalogue, reading it again only when the stored file has changed."""
    etag = s3.head_object(Bucket=BUCKET, Key=CATALOGUE_KEY)["ETag"]
    if _loaded.get("etag") != etag:
        stored = s3.get_object(Bucket=BUCKET, Key=CATALOGUE_KEY)
        rows = list(csv.DictReader(io.StringIO(stored["Body"].read().decode("utf-8"), newline="")))
        if not rows or not all(row.get("shop_id") and row.get("name") for row in rows):
            raise ValueError(f"{CATALOGUE_KEY} is empty or isn't a shop catalogue")
        _loaded.update(etag=stored["ETag"], catalogue=Catalogue(rows))
    return _loaded["catalogue"]


def _score(product: dict, shop: dict) -> dict:
    """Score a product at the shop's price, with the demand, fees and limits of that shop product."""
    price = shop["price_gbp"]
    if price is None:
        return {**profitability.score(product, None, None, False),
                "verdict_reason": "the shop has no price for this product"}
    query = urllib.parse.urlencode({"ident": shop["id"]})
    market = _get_json(f"{KEEPA_URL}/product?{query}")
    if not market:
        return profitability.score(product, None, None, False)
    market["price_gbp"] = price
    fees = _post_json(f"{SPAPI_URL}/products/fees/v0/feesEstimate",
                      {"ident": shop["id"], "price_gbp": price})
    gating = _get_json(f"{SPAPI_URL}/listings/restrictions?{query}")
    return {"market": market, **profitability.score(product, market, fees, gating["restricted"])}


def build_result(product: dict, decision: dict | None, catalogue: Catalogue) -> dict:
    """Match one product, apply its decision, and score it if nothing is left to ask."""
    answers = decisions.newest_answers(decision)
    cost, price_waiting = decisions.answer_price(product, answers.get("price"))
    match = decisions.answer_match(
        catalogue.match(product["name"], product.get("brand")), answers.get("match"))
    product = {**product, "unit_cost_gbp": cost}
    if match["outcome"] == "matched" and not price_waiting:
        scored = _score(product, match["shop_product"])
    else:
        scored = {"landed_cost_gbp": profitability.landed_cost_gbp(cost, product["weight_kg"])}
    return {
        **{k: product[k] for k in (
            "product_id", "name", "supplier", "source", "unit_cost_gbp", "weight_kg", "moq")},
        **match,
        "needs_review": price_waiting,
        "decided_at": decision and decision["decided_at"],
        "scored_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **scored,
    }


def rescore(product_id: str, catalogue: Catalogue) -> tuple[dict, bool] | None:
    """Store a product's new result, and return it with whether it has just become a BUY.

    The last result is read before the product and decision, and only replaced if it is
    still the last one. Otherwise another event got in between, so everything is read again.
    """
    key = {"product_id": product_id}
    for _ in range(ATTEMPTS):
        last, product, decision = (
            _plain(ddb.get_item(TableName=table, Key=key, ConsistentRead=True).get("Item"))
            for table in (RESULTS, PRODUCTS, DECISIONS))
        if not product:
            return None
        seen = last["revision"] if last else 0
        item = {**build_result(product, decision, catalogue), "revision": seen + 1}
        try:
            ddb.put_item(
                TableName=RESULTS,
                Item=_to_ddb(item),
                ConditionExpression="attribute_not_exists(product_id) OR revision = :seen",
                ExpressionAttributeValues={":seen": seen})
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            continue
        is_buy = item.get("verdict") == "BUY"
        return item, is_buy and (not last or last.get("verdict") != "BUY")
    raise RuntimeError(f"the result kept changing, after {ATTEMPTS} attempts")


def handler(event, context):
    """Rescore every changed product, then fail the batch if any of them failed."""
    changed = dict.fromkeys(
        rec["dynamodb"]["Keys"]["product_id"]["S"] for rec in event.get("Records", []))
    catalogue = load_catalogue()
    scored, buys, failed = 0, 0, {}
    with ThreadPoolExecutor(WORKERS) as pool:
        rescores = {product_id: pool.submit(rescore, product_id, catalogue) for product_id in changed}
    for product_id, future in rescores.items():
        try:
            outcome = future.result()
            if not outcome:
                continue
            item, newly_buy = outcome
            scored += 1
            if newly_buy and TOPIC_ARN:
                sns.publish(
                    TopicArn=TOPIC_ARN,
                    Subject=f"New BUY: {item['name'][:60]}",
                    Message=json.dumps({k: item.get(k) for k in (
                        "product_id", "name", "margin_pct", "roi_pct", "est_monthly_profit_gbp",
                        "supplier")}),
                )
                buys += 1
        except Exception as exc:
            failed[product_id] = f"{type(exc).__name__}: {exc}"
    print(json.dumps({"scored": scored, "new_buys": buys, "failed": failed}))
    if failed:
        raise RuntimeError(f"{len(failed)} of {len(changed)} products failed: {json.dumps(failed)}")
    return {"scored": scored, "new_buys": buys}
