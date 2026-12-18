"""Profitability Lambda: DynamoDB stream (products) → enrich via mock Keepa
+ mock Seller API → score → upsert `profitability` (keyed by EAN).

Multi-supplier dedup: results are keyed by EAN; when several suppliers offer
the same EAN, the cheapest landed cost wins the score and the full supplier
comparison is stored for the dashboard drawer. A product newly becoming BUY
publishes to the new-buy-alerts SNS topic.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.types import TypeDeserializer

from pipeline_shared import profitability

KEEPA_URL = os.environ.get("KEEPA_URL", "http://profit-mock-keepa:8000")
SPAPI_URL = os.environ.get("SPAPI_URL", "http://profit-mock-spapi:8000")
PRODUCTS_TABLE = os.environ.get("PRODUCTS_TABLE", "products")
RESULTS_TABLE = os.environ.get("RESULTS_TABLE", "profitability")
TOPIC_ARN = os.environ.get("NEW_BUY_TOPIC_ARN", "")

ddb = boto3.resource("dynamodb")
products = ddb.Table(PRODUCTS_TABLE)
results = ddb.Table(RESULTS_TABLE)
sns = boto3.client("sns")
_deser = TypeDeserializer()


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


def _suppliers_for_ean(ean: str) -> list[dict]:
    resp = products.query(
        IndexName="ean-index",
        KeyConditionExpression=boto3.dynamodb.conditions.Key("ean").eq(ean),
    )
    return [_plain(i) for i in resp["Items"]]


def _ident(product: dict) -> str:
    return product.get("ean") or product["product_id"].split("#", 1)[1]


def score_product(product: dict) -> dict | None:
    ean = product.get("ean")
    offers = _suppliers_for_ean(ean) if ean else [product]
    if not offers:
        offers = [product]
    ident = _ident(product)

    # cheapest landed cost wins the score
    def landed(p):
        return profitability.landed_cost_gbp(p["unit_cost_gbp"], p["weight_kg"])
    offers.sort(key=landed)
    best = offers[0]

    query = urllib.parse.urlencode({"ean": ident})
    market = _get_json(f"{KEEPA_URL}/product?{query}")
    fees = restricted = None
    if market:
        fees = _post_json(f"{SPAPI_URL}/products/fees/v0/feesEstimate", {
            "ident": ident, "price_gbp": market["price_gbp"],
            "weight_kg": best["weight_kg"],
        })
        gating = _get_json(f"{SPAPI_URL}/listings/restrictions?{query}")
        restricted = bool(gating and gating["restricted"])

    scored = profitability.score(best, market, fees, bool(restricted))
    item = {
        "ean": ident,
        "name": best["name"],
        "supplier": best["supplier"],
        "source": best["source"],
        "unit_cost_gbp": best["unit_cost_gbp"],
        "weight_kg": best["weight_kg"],
        "moq": best["moq"],
        "supplier_offers": [
            {"supplier": p["supplier"], "source": p["source"],
             "unit_cost_gbp": p["unit_cost_gbp"], "landed_cost_gbp": landed(p)}
            for p in offers
        ],
        "market": market,
        "scored_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **scored,
    }
    return item


def handler(event, context):
    scored, buys = 0, 0
    for rec in event.get("Records", []):
        if rec.get("eventName") not in ("INSERT", "MODIFY"):
            continue
        image = {k: _deser.deserialize(v) for k, v in rec["dynamodb"]["NewImage"].items()}
        product = _plain(image)
        item = score_product(product)
        if item is None:
            continue

        prev = results.get_item(Key={"ean": item["ean"]}).get("Item")
        results.put_item(Item=_to_ddb(item))
        scored += 1

        newly_buy = item["verdict"] == "BUY" and (not prev or prev.get("verdict") != "BUY")
        if newly_buy and TOPIC_ARN:
            buys += 1
            sns.publish(
                TopicArn=TOPIC_ARN,
                Subject=f"New BUY: {item['name'][:60]}",
                Message=json.dumps({
                    "ean": item["ean"], "name": item["name"],
                    "margin_pct": item.get("margin_pct"),
                    "roi_pct": item.get("roi_pct"),
                    "est_monthly_profit_gbp": item.get("est_monthly_profit_gbp"),
                    "supplier": item["supplier"],
                }, default=str),
            )
    print(json.dumps({"scored": scored, "new_buys": buys}))
    return {"scored": scored, "new_buys": buys}
