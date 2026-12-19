import copy
import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse
from decimal import Decimal
from types import SimpleNamespace

import boto3
import pytest
from boto3.dynamodb.types import TypeSerializer
from botocore.awsrequest import AWSResponse
from botocore.exceptions import ClientError

from pipeline_shared import normalize
from test_missing_feeds import ROOT, load

CATALOGUE = """shop_id,name,brand,description,price,currency
s1,Acme Speedlight - XB600,Acme,,100.00,USD
s2,Acme Toaster - TT210,Acme,,,
s3,Acme Kettle In Black - KT450,Acme,,100.00,USD
"""
MATCHED, NO_PRICE, UNSURE, UNKNOWN = (
    "Acme Speedlight - XB600", "Acme Toaster - TT210", "Acme Kettle In White - KT450",
    "Quillon Garden Chair - QGC77")


class FakeTable:
    def __init__(self):
        self.items, self.before_put = {}, None

    def get_item(self, Key, ConsistentRead):
        assert ConsistentRead
        item = self.items.get(Key["product_id"])
        return {"Item": copy.deepcopy(item)} if item else {}

    def put_item(self, Item, ConditionExpression, ExpressionAttributeValues):
        assert ConditionExpression == "attribute_not_exists(product_id) OR revision = :seen"
        if self.before_put:
            before_put, self.before_put = self.before_put, None
            before_put()
        stored = self.items.get(Item["product_id"])
        if stored and stored["revision"] != ExpressionAttributeValues[":seen"]:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
        self.items[Item["product_id"]] = copy.deepcopy(Item)


class FakeClient:
    """The DynamoDB client, which threads can share. Table objects can't be, so there are none."""

    def __init__(self, tables):
        self.tables = tables

    def get_item(self, TableName, **kwargs):
        return self.tables[TableName].get_item(**kwargs)

    def put_item(self, TableName, **kwargs):
        return self.tables[TableName].put_item(**kwargs)


class FakeS3:
    def __init__(self):
        self.catalogue, self.reads = CATALOGUE, 0

    def head_object(self, Bucket, Key):
        if self.catalogue is None:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"ETag": str(hash(self.catalogue))}

    def get_object(self, Bucket, Key):
        self.reads += 1
        return {**self.head_object(Bucket, Key), "Body": io.BytesIO(self.catalogue.encode())}


class FakeSns(list):
    def publish(self, **message):
        self.append(json.loads(message["Message"]))


class Pipeline:
    """The profitability Lambda with stand-ins for its tables, catalogue, alerts and mocks."""

    def __init__(self, monkeypatch):
        tables = {name: FakeTable() for name in ("products", "decisions", "profitability")}
        self.s3, self.alerts = FakeS3(), FakeSns()
        clients = {"s3": self.s3, "sns": self.alerts}
        monkeypatch.setattr(boto3, "client", lambda name: clients[name])
        monkeypatch.setattr(boto3, "resource", lambda name: SimpleNamespace(
            meta=SimpleNamespace(client=FakeClient(tables))))
        monkeypatch.setenv("NEW_BUY_TOPIC_ARN", "topic")
        self.lam = load("lambdas/profitability/handler")
        self.products, self.decisions, self.results = tables.values()
        self.market = {"price_gbp": 1.0, "avg_price_90d_gbp": 79.0, "sales_rank": 900,
                       "units_sold_30d": 400, "offer_count": 3}
        self.looked_up = []
        monkeypatch.setattr(self.lam, "_get_json", self.get)
        monkeypatch.setattr(self.lam, "_post_json", self.post)

    def get(self, url):
        url = urllib.parse.urlsplit(url)
        self.looked_up.append((url.path, urllib.parse.parse_qs(url.query)["ident"][0]))
        return {"restricted": False} if "restrictions" in url.path else copy.deepcopy(self.market)

    def post(self, url, body):
        self.looked_up.append((urllib.parse.urlsplit(url).path, *body.values()))
        return {"total_fees_gbp": 12.0}

    def add(self, name, number=1, supplier="Sender", price="20.00", needs_review="false"):
        row = f"{supplier},email,N-{number},{name},Acme,{price},GBP,0.5,10,list.csv,1,{needs_review}"
        records, rejects = normalize.parse("email", ",".join(normalize.COLUMNS) + "\n" + row)
        assert rejects == []
        item = self.lam._to_ddb(records[0].to_item())
        self.products.items[item["product_id"]] = item
        return item["product_id"]

    def run(self, *product_ids, event="MODIFY"):
        self.lam.handler({"Records": [
            {"eventName": event, "dynamodb": {"Keys": {"product_id": {"S": product_id}}}}
            for product_id in product_ids]}, None)
        return self.results.items.get(product_ids[0])

    def send(self, *args, **kwargs):
        return self.run(self.add(*args, **kwargs))

    def answer(self, *answers, number=1):
        """Save these answers, oldest first, as the dashboard does."""
        *earlier, last = [{"decided_at": f"2026-01-0{n}", **a} for n, a in enumerate(answers, 1)]
        product_id = f"Sender#N-{number}"
        self.decisions.items[product_id] = self.lam._to_ddb(
            {"product_id": product_id, **last, "previous": earlier})
        return self.run(product_id)

    def undo(self, number=1):
        self.decisions.items.pop(f"Sender#N-{number}")
        return self.run(f"Sender#N-{number}", event="REMOVE")


def match(choice, about="s3"):
    return {"question": "match", "decision": choice, "about": about}


def price(amount, about="20.0 GBP"):
    if amount is None:
        return {"question": "price", "decision": "not_sure", "about": about}
    return {"question": "price", "decision": "price", "price_gbp": amount, "about": about}


def state(result):
    return result["outcome"], result["needs_review"], result.get("verdict")


WAITING_MATCH = ("needs_review", False, None)
WAITING_PRICE = ("matched", True, None)
BUY = ("matched", False, "BUY")


@pytest.fixture
def pipeline(monkeypatch):
    return Pipeline(monkeypatch)


def test_a_matched_product_is_scored_at_the_shops_price(pipeline):
    result = pipeline.send(MATCHED)
    assert state(result) == BUY
    assert result["shop_product"] == {"id": "s1", "name": MATCHED, "price_gbp": Decimal("79.0")}
    assert result["amazon_price_gbp"] == 79
    assert [a["product_id"] for a in pipeline.alerts] == ["Sender#N-1"]


def test_offers_for_one_shop_product_get_the_same_demand_fees_and_limits(pipeline):
    pipeline.send(MATCHED)
    first, pipeline.looked_up = pipeline.looked_up, []
    other = pipeline.send(MATCHED, supplier="Other", price="30.00")
    assert pipeline.looked_up == first == [
        ("/product", "s1"), ("/products/fees/v0/feesEstimate", "s1", 79.0),
        ("/listings/restrictions", "s1")]
    assert pipeline.results.items["Sender#N-1"]["market"] == other["market"]
    assert other["product_id"] == "Other#N-1"


def test_a_matched_product_without_a_shop_price_has_no_data(pipeline):
    result = pipeline.send(NO_PRICE)
    assert state(result) == ("matched", False, "NO_DATA")
    assert result["verdict_reason"] == "the shop has no price for this product"
    assert "price_gbp" not in result["shop_product"]
    assert pipeline.looked_up == pipeline.alerts == []


def test_a_product_the_shop_does_not_sell_gets_no_verdict(pipeline):
    result = pipeline.send(UNKNOWN)
    assert state(result) == ("no_match", False, None)
    assert "shop_product" not in result
    assert result["landed_cost_gbp"] > 20


@pytest.mark.parametrize("name, needs_review, expected", [
    (UNSURE, "false", WAITING_MATCH), (MATCHED, "true", WAITING_PRICE),
    (UNSURE, "true", ("needs_review", True, None))])
def test_a_waiting_product_has_no_verdict_and_sends_no_alert(pipeline, name, needs_review, expected):
    assert state(pipeline.send(name, needs_review=needs_review)) == expected
    assert pipeline.alerts == pipeline.looked_up == []


@pytest.mark.parametrize("choice, expected", [
    ("same", BUY), ("different", ("no_match", False, None)), ("not_sure", WAITING_MATCH)])
def test_each_match_answer_is_used_and_undone(pipeline, choice, expected):
    before = pipeline.send(UNSURE)
    assert state(before) == WAITING_MATCH
    result = pipeline.answer(match(choice))
    assert state(result) == expected
    assert result["decided_at"] == "2026-01-01"
    after = pipeline.undo()
    changing = ("revision", "scored_at")
    assert {k: v for k, v in after.items() if k not in changing} == {
        k: v for k, v in before.items() if k not in changing}
    assert len(pipeline.alerts) == (choice == "same")


def test_a_corrected_price_replaces_the_cost_and_is_undone(pipeline):
    pipeline.send(MATCHED, needs_review="true")
    result = pipeline.answer(price(4.9))
    assert state(result) == BUY
    assert result["unit_cost_gbp"] == Decimal("4.9")
    result = pipeline.undo()
    assert state(result) == WAITING_PRICE
    assert result["unit_cost_gbp"] == 20


def test_not_sure_about_a_price_keeps_waiting(pipeline):
    pipeline.send(MATCHED, needs_review="true")
    assert state(pipeline.answer(price(None))) == WAITING_PRICE
    assert state(pipeline.answer(price(4.9), price(None))) == WAITING_PRICE


def test_a_product_can_need_a_price_and_then_a_match(pipeline):
    pipeline.send(UNSURE, needs_review="true")
    assert state(pipeline.answer(price(4.9))) == WAITING_MATCH
    assert state(pipeline.answer(price(4.9), match("not_sure"))) == WAITING_MATCH
    result = pipeline.answer(price(4.9), match("not_sure"), match("same"))
    assert state(result) == BUY
    assert result["unit_cost_gbp"] == Decimal("4.9")
    assert state(pipeline.answer(price(4.9))) == WAITING_MATCH


def test_sending_the_list_again_keeps_both_answers(pipeline):
    pipeline.send(UNSURE, needs_review="true")
    first = pipeline.answer(price(4.9), match("same"))
    again = pipeline.send(UNSURE, needs_review="true")
    assert state(first) == state(again) == BUY
    assert again["unit_cost_gbp"] == Decimal("4.9")
    assert len(pipeline.alerts) == 1


def test_a_changed_suggestion_asks_again(pipeline):
    pipeline.send(UNSURE)
    assert state(pipeline.answer(match("same"))) == BUY
    pipeline.s3.catalogue = CATALOGUE.replace("s3,", "s9,")
    result = pipeline.send(UNSURE)
    assert state(result) == WAITING_MATCH
    assert result["shop_product"]["id"] == "s9"
    assert "the suggestion has changed since" in result["match_reason"]
    assert state(pipeline.answer(match("same"), match("not_sure", "s9"))) == WAITING_MATCH
    assert state(pipeline.answer(match("same"), match("same", "s9"))) == BUY


def test_a_changed_suggestion_asks_again_after_different(pipeline):
    pipeline.send(UNSURE)
    assert state(pipeline.answer(match("different"))) == ("no_match", False, None)
    pipeline.s3.catalogue = CATALOGUE.replace("s3,", "s9,")
    assert state(pipeline.send(UNSURE)) == WAITING_MATCH


def test_a_certain_match_to_another_product_still_asks_again_after_same(pipeline):
    pipeline.send(MATCHED)
    assert state(pipeline.answer(match("same", "s7"))) == WAITING_MATCH


@pytest.mark.parametrize("needs_review", ["true", "false"])
def test_a_changed_supplier_price_asks_again(pipeline, needs_review):
    pipeline.send(MATCHED, needs_review="true")
    assert state(pipeline.answer(price(4.9))) == BUY
    result = pipeline.send(MATCHED, price="21.00", needs_review=needs_review)
    assert state(result) == WAITING_PRICE
    assert result["unit_cost_gbp"] == 21
    assert state(pipeline.answer(price(4.9), price(None, "21.0 GBP"))) == WAITING_PRICE
    assert state(pipeline.answer(price(4.9), price(5.1, "21.0 GBP"))) == BUY


def test_an_older_event_cannot_overwrite_a_newer_decision(pipeline):
    pipeline.send(UNSURE)
    pipeline.results.before_put = lambda: pipeline.answer(match("same"))
    assert state(pipeline.send(UNSURE)) == BUY
    pipeline.results.before_put = pipeline.undo
    assert state(pipeline.send(UNSURE)) == WAITING_MATCH


def test_a_result_that_never_settles_fails(pipeline):
    def again():
        pipeline.results.items["Sender#N-1"]["revision"] += 1
        pipeline.results.before_put = again
    pipeline.send(UNSURE)
    pipeline.results.before_put = again
    with pytest.raises(RuntimeError, match="kept changing"):
        pipeline.send(UNSURE)


def test_a_decision_for_an_unknown_product_is_ignored(pipeline):
    assert pipeline.answer(match("same")) is None


def test_the_catalogue_is_read_once_until_a_new_one_is_stored(pipeline):
    pipeline.send(MATCHED)
    pipeline.send(MATCHED)
    assert pipeline.s3.reads == 1
    pipeline.s3.catalogue = CATALOGUE.replace("100.00", "200.00")
    assert pipeline.send(MATCHED)["amazon_price_gbp"] == 158


@pytest.mark.parametrize("catalogue", [
    None, "", "shop_id,name,brand,description,price,currency\n", "<html>\nnot a catalogue\n",
    CATALOGUE + ",No ID,Acme,,1,USD\n"])
def test_a_missing_or_unusable_catalogue_fails_even_after_a_good_one(pipeline, catalogue):
    before = copy.deepcopy(pipeline.send(MATCHED))
    pipeline.s3.catalogue = catalogue
    with pytest.raises((ClientError, ValueError)):
        pipeline.send(MATCHED)
    assert pipeline.results.items == {"Sender#N-1": before}


@pytest.mark.parametrize("lookup", ["/product", "/products/fees/v0/feesEstimate", "/listings/restrictions"])
def test_a_mock_that_is_down_fails_without_storing_a_result(pipeline, monkeypatch, lookup):
    def down(real):
        def call(url, *body):
            if urllib.parse.urlsplit(url).path == lookup:
                raise urllib.error.URLError("refused")
            return real(url, *body)
        return call
    monkeypatch.setattr(pipeline.lam, "_get_json", down(pipeline.get))
    monkeypatch.setattr(pipeline.lam, "_post_json", down(pipeline.post))
    with pytest.raises(RuntimeError, match="1 of 1 products failed.*refused"):
        pipeline.send(MATCHED)
    assert pipeline.results.items == {}


@pytest.mark.parametrize("bad", [
    {"decision": "same"},
    {"decision": "maybe", "question": "match", "about": "s3"},
    {"decision": "price", "question": "match", "about": "s3"},
    {"decision": "same", "question": "match"},
    {"decision": "price", "question": "price", "about": "20.0 GBP"},
    {"decision": "price", "question": "price", "about": "20.0 GBP", "price_gbp": "cheap"},
    {"decision": "price", "question": "price", "about": "20.0 GBP", "price_gbp": -1},
])
def test_a_bad_decision_fails_and_the_rest_of_the_batch_is_scored(pipeline, bad):
    before = copy.deepcopy(pipeline.send(UNSURE))
    pipeline.add(MATCHED, number=2)
    pipeline.decisions.items["Sender#N-1"] = {
        "product_id": "Sender#N-1", "decided_at": "2026-01-01", "previous": [], **bad}
    with pytest.raises(RuntimeError, match="1 of 2 products failed.*unusable decision"):
        pipeline.run("Sender#N-1", "Sender#N-2")
    assert pipeline.results.items["Sender#N-1"] == before
    assert state(pipeline.results.items["Sender#N-2"]) == BUY


def test_products_in_a_batch_are_scored_at_the_same_time(pipeline, monkeypatch):
    both = threading.Barrier(2, timeout=10)

    def wait_for_the_other(url, body):
        both.wait()
        return pipeline.post(url, body)

    monkeypatch.setattr(pipeline.lam, "_post_json", wait_for_the_other)
    ids = [pipeline.add(MATCHED, number) for number in (1, 2)]
    pipeline.run(*ids)
    assert set(pipeline.results.items) == set(ids)
    assert [alert["product_id"] for alert in pipeline.alerts] == ids


def test_threads_sharing_the_real_client_never_mix_up_products(monkeypatch):
    client = boto3.resource("dynamodb", region_name="eu-west-2", aws_access_key_id="test",
                            aws_secret_access_key="test").meta.client
    stored = {"products": {}, "decisions": {}, "profitability": {}}

    def answer(request, **kwargs):
        body = json.loads(request.body)
        table, reply = stored[body["TableName"]], {}
        if "Item" in body:
            table[body["Item"]["product_id"]["S"]] = body["Item"]
        else:
            time.sleep(0.001)
            item = table.get(body["Key"]["product_id"]["S"])
            reply = {"Item": item} if item else {}
        raw = SimpleNamespace(stream=lambda *args, **kwargs: iter([json.dumps(reply).encode()]))
        return AWSResponse(request.url, 200, {}, raw)

    client.meta.events.register("before-send.dynamodb", answer)
    pipeline = Pipeline(monkeypatch)
    ids = [pipeline.add(UNKNOWN, n, price=f"{n}.00") for n in range(1, 301)]
    serializer = TypeSerializer()
    stored["products"].update({key: {k: serializer.serialize(v) for k, v in item.items()}
                               for key, item in pipeline.products.items.items()})
    monkeypatch.setattr(pipeline.lam, "ddb", client)
    pipeline.run(*ids)
    assert {key: float(item["unit_cost_gbp"]["N"]) for key, item in stored["profitability"].items()} == {
        key: float(n) for n, key in enumerate(ids, 1)}


def test_only_the_products_stream_skips_deletions():
    config = (ROOT / "infra" / "lambdas.tf").read_text()
    mappings = dict(re.findall(r'"aws_lambda_event_source_mapping" "(\w+)" \{(.*?)\n\}', config, re.S))
    patterns = re.findall(r"pattern += (.*)", mappings["products_stream"])
    assert patterns == ['jsonencode({ eventName = ["INSERT", "MODIFY"] })']
    assert "filter" not in mappings["decisions_stream"], "undoing a first decision deletes it, and must rescore"


def test_both_streams_retry_and_then_use_the_dead_letter_queue():
    config = (ROOT / "infra" / "lambdas.tf").read_text()
    mappings = re.findall(r'"aws_lambda_event_source_mapping" "(\w+)" \{(.*?)\n\}', config, re.S)
    assert [name for name, _ in mappings] == ["products_stream", "decisions_stream"]
    for _, body in mappings:
        assert re.search(r"maximum_retry_attempts += 2\n", body)
        assert "destination_arn = aws_sqs_queue.profitability_dlq.arn" in body
