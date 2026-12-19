import copy
import io
import json
from decimal import Decimal

import openpyxl
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from dashboard.api import main
from pipeline_shared.normalize import COLUMNS
from test_missing_feeds import ROOT, load


class FakeTable:
    def __init__(self, key, items):
        self.key = key
        self.items = {i[key]: i for i in items}

    def scan(self, ExclusiveStartKey=0, **kwargs):
        items = list(self.items.values())[ExclusiveStartKey:ExclusiveStartKey + 2]
        page = {"Items": copy.deepcopy(items)}
        if ExclusiveStartKey + 2 < len(self.items):
            page["LastEvaluatedKey"] = ExclusiveStartKey + 2
        return page

    def get_item(self, Key, **kwargs):
        item = self.items.get(Key[self.key])
        return {"Item": copy.deepcopy(item)} if item else {}

    def put_item(self, Item):
        self.items[Item[self.key]] = copy.deepcopy(Item)

    def delete_item(self, Key):
        self.items.pop(Key[self.key], None)


class FakeDdb(dict):
    def Table(self, name):
        return self[name]


class FakeS3(dict):
    def get_object(self, Bucket, Key, **kwargs):
        if Key not in self:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        body = self[Key]
        return {"Body": io.BytesIO(body if isinstance(body, bytes) else body.encode())}


class FakeSqs:
    def get_queue_url(self, QueueName):
        return {"QueueUrl": QueueName}

    def get_queue_attributes(self, QueueUrl, AttributeNames):
        return {"Attributes": {"ApproximateNumberOfMessages": "1"}}


def product(number, source="email", **fields):
    return {"product_id": f"Acme#{number}", "name": f"Gadget {number}", "supplier": "Acme",
            "source": source, "unit_cost_gbp": Decimal("4"), "unit_cost_original": Decimal("5.0"),
            "currency_original": "USD", "weight_kg": Decimal("0.5"), "original_file": "list.csv", "original_row": Decimal(1), "needs_review": False, **fields}


def result(number, verdict="BUY", **fields):
    return {"product_id": f"Acme#{number}",
            "name": f"Gadget {number}", "supplier": "Acme", "source": "email", "unit_cost_gbp": Decimal("4"), "weight_kg": Decimal("0.5"),
            "landed_cost_gbp": Decimal("6.72"), "amazon_price_gbp": Decimal("20"),
            "total_fees_gbp": Decimal("5"), "allowances_gbp": Decimal("1"),
            "profit_gbp": Decimal("7.28"), "margin_pct": Decimal("0.364"),
            "verdict": verdict, "scored_at": "2026-01-02T00:00:00+00:00", **fields}


SHOP = {"id": "s1", "name": "Gadget A-12/B", "price_gbp": Decimal("20")}


def run(key, accepted, rejected, at="2026-01-01T00:00:00+00:00"):
    return {"run_id": f"{key}{at}", "source": key.split("/")[0], "key": key,
            "rows_in": Decimal(accepted + rejected), "accepted": Decimal(accepted),
            "rejected": Decimal(rejected), "finished_at": at}


@pytest.fixture
def tables(monkeypatch, tmp_path):
    ddb = FakeDdb(
        products=FakeTable("product_id", [product(n) for n in range(1, 10)]
                           + [product(10, "email_scan", needs_review=True)]),
        profitability=FakeTable("product_id", [
            result(1, "BUY", outcome="matched", shop_product=SHOP),
            result(2, "WATCH", outcome="matched", shop_product=SHOP),
            result(3, "SKIP", outcome="matched", shop_product=SHOP),
            result(4, "NO_DATA", outcome="matched", shop_product={"id": "s2", "name": "Gadget 4"}),
            result(5, "BUY", outcome="needs_review", shop_product=SHOP, match_reason="Close"),
            result(6, "BUY", outcome="matched", shop_product=SHOP, needs_review=True),
            result(7, None, outcome="no_match"),
        ]),
        runs=FakeTable("run_id", [run("email/2026-01-01/101010_list.csv", 10, 3)]),
        decisions=FakeTable("product_id", []),
    )
    monkeypatch.setattr(main, "ddb", ddb)
    monkeypatch.setattr(main, "s3", FakeS3())
    monkeypatch.setattr(main, "sqs", FakeSqs())
    monkeypatch.setattr(main, "ACCURACY_FILE", str(tmp_path / "accuracy.json"))
    monkeypatch.setattr(main, "_cache", {})
    return ddb


@pytest.fixture
def client(tables):
    client = TestClient(main.app)
    assert client.post("/api/login", json={"username": main.USER, "password": main.PASSWORD}).is_success
    return client


def decide(client, decision, number=5, **fields):
    return client.post("/api/decisions",
                       json={"product_id": f"Acme#{number}", "decision": decision, **fields})


def undo(client, number=5):
    return client.post("/api/decisions/undo", json={"product_id": f"Acme#{number}"})


def saved(tables, number=5):
    item = tables["decisions"].items.get(f"Acme#{number}")
    return item and (item["decision"], item.get("price_gbp"))


def test_every_data_route_needs_a_login(tables):
    routes = [r for r in main.app.routes if isinstance(r, APIRoute)
              and r.path not in ("/api/login", "/api/logout")]
    assert len(routes) >= 9
    for route in routes:
        for method in route.methods:
            assert TestClient(main.app).request(method, route.path).status_code == 401, route.path


@pytest.mark.parametrize("cookie", ["", "demo", "demo.bad", "demo.b\u00e9d"])
def test_forged_session_is_refused(tables, cookie):
    headers = {"cookie": f"session={cookie}".encode("latin-1")}
    assert TestClient(main.app).get("/api/overview", headers=headers).status_code == 401


def test_wrong_login_is_refused(tables):
    login = {"username": "d\u00e9mo", "password": "x"}
    assert TestClient(main.app).post("/api/login", json=login).status_code == 401


def test_overview_accounts_for_every_row_sent(client):
    body = client.get("/api/overview").json()
    flow = {(f["stage"], f["end"]): f["count"] for f in body["flow"]}
    assert flow == {
        ("matched", "BUY"): 1, ("matched", "WATCH"): 1, ("matched", "SKIP"): 1,
        ("matched", "NO_DATA"): 1, ("needs_review", "WAITING"): 3, ("no_match", "NO_MATCH"): 1,
        ("not_matched_yet", "NO_RESULT"): 2,
    }
    assert body["sent"] == 13 == body["rejected"] + sum(flow.values())
    assert body["sent"] == sum(s["accepted"] + s["rejected"] for s in body["sources"])
    assert body["to_review"] == 3


def test_a_waiting_row_is_never_a_buy(client):
    assert [r["product_id"] for r in client.get("/api/overview").json()["best_buys"]] == ["Acme#1"]
    row = next(r for r in client.get("/api/products").json()["items"] if r["item_number"] == "5")
    assert (row["end"], row["profit"], row["price"]) == ("WAITING", None, None)


def test_a_list_sent_again_is_counted_once(client, tables):
    tables["runs"].put_item(run("email/2026-01-02/111111_list.csv", 11, 2, "2026-01-02T00:00:00+00:00"))
    tables["runs"].put_item(run("email/2026-01-02/111111_other.csv", 0, 4))
    assert client.get("/api/overview").json()["rejected"] == 6


def test_empty_pipeline_has_an_empty_overview(client, tables):
    for table in tables.values():
        table.items.clear()
    body = client.get("/api/overview").json()
    assert (body["sent"], body["flow"], body["best_buys"], body["updated_at"]) == (0, [], [], None)


def test_costs_add_up_to_the_profit(client):
    row = client.get("/api/products").json()["items"][0]
    spent = sum(row[k] for k in ("cost", "shipping", "tax", "fees", "allowances"))
    assert row["price"] - spent == pytest.approx(row["profit"])


def test_offers_for_one_shop_product_are_compared_cheapest_first(client, tables):
    tables["profitability"].put_item(result(2, "WATCH", outcome="matched", shop_product=SHOP,
                                            supplier="Other", landed_cost_gbp=Decimal("3.5")))
    rows = {r["item_number"]: r["offers"] for r in client.get("/api/products").json()["items"]}
    assert [(o["product_id"], o["supplier"], o["landed_cost_gbp"]) for o in rows["1"]] == [
        ("Acme#2", "Other", 3.5), ("Acme#1", "Acme", 6.72), ("Acme#3", "Acme", 6.72)]
    assert rows["1"] == rows["2"] == rows["3"]
    assert len(rows["4"]) == 1
    assert rows["5"] == rows["6"] == rows["7"] == rows["8"] == []


def test_a_matched_product_without_a_shop_price_is_shown(client):
    row = next(r for r in client.get("/api/products").json()["items"] if r["item_number"] == "4")
    assert (row["end"], row["shop_product"]) == ("NO_DATA", {"id": "s2", "name": "Gadget 4"})


@pytest.mark.parametrize("decision", ["same", "different", "not_sure"])
def test_each_decision_is_saved_and_undone(client, tables, decision):
    assert decide(client, decision).is_success
    assert saved(tables) == (decision, None)
    assert undo(client).is_success
    assert saved(tables) is None
    assert undo(client).status_code == 404


def test_undo_restores_the_decision_that_was_replaced(client, tables):
    decide(client, "price", 6, price_gbp=4.9)
    first = copy.deepcopy(tables["decisions"].items["Acme#6"])
    decide(client, "not_sure", 6)
    decide(client, "price", 6, price_gbp=5.1)
    assert saved(tables, 6) == ("price", Decimal("5.1"))
    undo(client, 6)
    assert saved(tables, 6) == ("not_sure", None)
    undo(client, 6)
    assert tables["decisions"].items["Acme#6"] == first
    undo(client, 6)
    assert saved(tables, 6) is None


def test_repeating_a_decision_leaves_one_step_to_undo(client, tables):
    decide(client, "same")
    decide(client, "same")
    undo(client)
    assert saved(tables) is None


def test_a_decision_leaves_the_queue_but_not_the_waiting_count(client):
    decide(client, "same")
    decide(client, "not_sure", 6)
    body = client.get("/api/review").json()
    assert [r["item_number"] for r in body["items"]] == ["10", "6"]
    assert sorted(r["item_number"] for r in body["decided"]) == ["5", "6"]
    overview = client.get("/api/overview").json()
    assert (overview["to_review"], overview["pending"]) == (2, 2)
    assert sum(f["count"] for f in overview["flow"] if f["end"] == "WAITING") == 3


@pytest.mark.parametrize("body", [
    {"decision": "maybe"},
    {"decision": None},
    {},
    {"decision": "price"},
    {"decision": "price", "price_gbp": 0},
    {"decision": "price", "price_gbp": -1},
    {"decision": "price", "price_gbp": 0.001},
    {"decision": "price", "price_gbp": "4.90"},
    {"decision": "price", "price_gbp": True},
    {"decision": "price", "price_gbp": 10_000_000},
    {"decision": "same", "price_gbp": 4.9},
])
def test_bad_decision_is_refused_and_nothing_is_saved(client, tables, body):
    number = 6 if body.get("decision") == "price" else 5
    response = client.post("/api/decisions", json={"product_id": f"Acme#{number}", **body})
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert tables["decisions"].items == {}


@pytest.mark.parametrize("price", ["NaN", "Infinity"])
def test_a_price_that_is_not_finite_is_refused(client, tables, price):
    body = f'{{"product_id": "Acme#6", "decision": "price", "price_gbp": {price}}}'
    response = client.post("/api/decisions", content=body, headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert tables["decisions"].items == {}


DECISIONS = {"same": {}, "different": {}, "not_sure": {}, "price": {"price_gbp": 4.9}}
MATCH, PRICE, SCORED, NO_MATCH, NOT_MATCHED_YET = 5, 6, 1, 7, 8
ALLOWED = {MATCH: {"same", "different", "not_sure"}, PRICE: {"price", "not_sure"}}


@pytest.mark.parametrize("decision", DECISIONS)
@pytest.mark.parametrize("number", [MATCH, PRICE, SCORED, NO_MATCH, NOT_MATCHED_YET])
def test_a_decision_must_answer_the_question_the_row_asks(client, tables, number, decision):
    response = decide(client, decision, number, **DECISIONS[decision])
    if decision in ALLOWED.get(number, ()):
        assert response.is_success
        assert saved(tables, number)[0] == decision
    else:
        assert response.status_code == 422
        assert "Nothing was saved" in response.json()["detail"]
        assert tables["decisions"].items == {}


@pytest.mark.parametrize("number, first, second", [
    (number, first, second) for number, allowed in ALLOWED.items()
    for first in sorted(allowed) for second in DECISIONS if first != second])
def test_changing_your_mind_must_also_answer_the_question(client, tables, number, first, second):
    decide(client, first, number, **DECISIONS[first])
    before = copy.deepcopy(tables["decisions"].items)
    response = decide(client, second, number, **DECISIONS[second])
    if second in ALLOWED[number]:
        assert response.is_success
        assert saved(tables, number)[0] == second
        undo(client, number)
    else:
        assert response.status_code == 422
    assert tables["decisions"].items == before


def test_a_decision_the_pipeline_has_used_can_only_be_undone(client, tables):
    decide(client, "same")
    use(tables, 5, "BUY", outcome="matched", shop_product=SHOP)
    assert decide(client, "different").status_code == 422
    assert saved(tables) == ("same", None)
    assert undo(client).is_success
    assert saved(tables) is None


def use(tables, number, verdict=None, **fields):
    """Store the result the pipeline gives after reading the saved decision."""
    decision = tables["decisions"].items.get(f"Acme#{number}")
    if decision:
        fields["decided_at"] = decision["decided_at"]
    tables["profitability"].put_item(result(number, verdict, **fields))


def review(client, number):
    body = client.get("/api/review").json()
    waiting = next((r for r in body["items"] if r["item_number"] == str(number)), None)
    return waiting and (waiting["question"], waiting["answer"])


def test_a_decision_is_saved_with_what_it_was_about(client, tables):
    decide(client, "same")
    decide(client, "price", 6, price_gbp=4.9)
    about = {number: (item["question"], item["about"]) for number, item in tables["decisions"].items.items()}
    assert about == {"Acme#5": ("match", "s1"), "Acme#6": ("price", "5.0 USD")}


def test_a_new_result_shows_at_once_and_is_pending_until_then(client, tables):
    client.get("/api/overview")
    decide(client, "same")
    assert client.get("/api/overview").json()["pending"] == 1
    use(tables, 5, "BUY", outcome="matched", shop_product=SHOP)
    body = client.get("/api/overview").json()
    assert (body["pending"], len(body["best_buys"])) == (0, 2)
    undo(client)
    assert client.get("/api/overview").json()["pending"] == 1
    use(tables, 5, outcome="needs_review", shop_product=SHOP)
    assert client.get("/api/overview").json()["pending"] == 0
    assert review(client, 5) == ("match", None)


def test_a_corrected_price_can_be_followed_by_a_match_question(client, tables):
    decide(client, "price", 6, price_gbp=4.9)
    assert review(client, 6) is None
    use(tables, 6, outcome="needs_review", shop_product=SHOP)
    assert review(client, 6) == ("match", None)
    assert "Acme#6" in [r["product_id"] for r in client.get("/api/review").json()["decided"]]
    assert decide(client, "same", 6).is_success
    assert [(a["question"], a["decision"]) for a in tables["decisions"].items["Acme#6"]["previous"]] == [
        ("price", "price")]


@pytest.mark.parametrize("number, decision, changed", [
    (5, "same", {"outcome": "needs_review", "shop_product": {**SHOP, "id": "s9"}}),
    (6, "price", {"outcome": "matched", "shop_product": SHOP, "needs_review": True}),
])
def test_an_answer_about_something_that_changed_is_asked_again(client, tables, number, decision, changed):
    price = DECISIONS[decision]
    decide(client, decision, number, **price)
    assert review(client, number) is None
    tables["products"].put_item(product(number, unit_cost_original=Decimal("6.5")))
    main._cache.clear()
    use(tables, number, **changed)
    question, answer = review(client, number)
    assert answer == {"decision": decision, "price_gbp": price.get("price_gbp"), "outdated": True}
    assert decide(client, decision, number, **price).is_success
    assert review(client, number) is None
    assert len(tables["decisions"].items[f"Acme#{number}"]["previous"]) == 1


def test_a_decision_about_an_older_page_is_refused(client, tables):
    assert decide(client, "same", about="s1").is_success
    undo(client)
    response = decide(client, "same", about="s7")
    assert response.status_code == 409
    assert "Nothing was saved" in response.json()["detail"]
    assert tables["decisions"].items == {}


def test_a_broken_decision_does_not_break_the_pages_and_can_be_undone(client, tables):
    tables["decisions"].put_item({"product_id": "Acme#5", "decision": "maybe"})
    decide(client, "not_sure", 6)
    assert len(client.get("/api/review").json()["decided"]) == 2
    assert undo(client).is_success
    assert "Acme#5" not in tables["decisions"].items


def test_unknown_product_is_refused_and_nothing_is_saved(client, tables):
    response = decide(client, "same", 99)
    assert response.status_code == 404
    assert "Acme#99" in response.json()["detail"]
    assert tables["decisions"].items == {}


def test_differing_characters_are_marked():
    def marked(text, other):
        pieces = main._differences(text, other)
        return "".join(piece if differs else " " for piece, differs in pieces).split()
    assert marked("Mount 010-10936-00", "mount - 010-10823-00") == ["936"]
    assert marked("Red Camera AB150R", "Camera AB150/B Black") == ["Red", "R"]
    assert "".join(p for p, _ in main._differences("A  b\tc", "x")) == "A  b\tc"


def test_rejected_rows_are_explained(client):
    key = "email/2026-01-01/101010_list.csv"
    main.s3[f"rejected/{key.replace('/', '_')}.jsonl"] = "\n".join(json.dumps(r) for r in [
        {"source": "email", "reason": "missing price", "row": {"name": "Widget", "original_row": "7"}},
        {"source": "email", "reason": "missing name", "row": {}},
    ])
    body = client.get("/api/sources/email").json()
    assert body["rejects"] == [
        {"name": "Widget", "row": "7", "reason": "missing price"},
        {"name": "Unnamed row", "row": None, "reason": "missing name"},
    ]


@pytest.mark.parametrize("original, shown", [
    ("list.csv", "list.csv"),
    ("email/2026-01-01/101010_list.csv", "101010_list.csv"),
    ("https://shop.example/a/index.html", "https://shop.example/a/index.html"),
    (None, ""),
])
def test_a_stored_file_is_shown_by_its_name(client, tables, original, shown):
    tables["products"].put_item(product(1, original_file=original))
    assert client.get("/api/products").json()["items"][0]["original_file"] == shown


def land(tables, source, name, content, original_row=1, key=None):
    """Store an original and the shared file made from it, as the sources do."""
    key = key or f"originals/{source}/2026-01-01/101010_{name}"
    main.s3[key] = content
    row = ["Acme", source, "A-1", "Gadget", "", "1404.5", "EUR", "0.5", "10", key, str(original_row), "false"]
    landed = f"{source}/2026-01-01/offers_101010.csv"
    main.s3[landed] = f"{','.join(COLUMNS)}\n{','.join(row)}\n"
    tables["runs"].put_item(run(landed, 1, 0, "2026-01-03T00:00:00+00:00"))
    return dict(zip(COLUMNS, row))


def excel(*rows):
    workbook = openpyxl.Workbook()
    for row in rows:
        workbook.active.append(row)
    buf = io.BytesIO()
    workbook.save(buf)
    return buf.getvalue()


def pdf():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("L", (60, 40), 200).save(buf, "PDF")
    return buf.getvalue()


HTML = ["<h1>Prices</h1>", "<thead></thead>", "<tbody>", "<tr><td>A-1</td><td><b>1</b></td></tr>",
        "<tr><td>A-2</td></tr>", "<tr><td>A-3</td></tr>", "</tbody>"]
DROP = ["item_number;name;price", "A-1;Gadget;1.404,50", "A-2;Lamp;3,00"]


@pytest.mark.parametrize("source, name, content, row, expected", [
    ("scrape", "page_0001.html", "\n".join(HTML), 1, {"kind": "text", "lines": HTML[1:6]}),
    ("file_drop", "offers.csv", "\n".join(DROP), 1, {"kind": "text", "lines": DROP}),
    ("api", "page_0001.json", json.dumps({"items": [{"item_number": "A-0"}, {"item_number": "A-1"}]}), 2,
     {"kind": "text", "lines": ["{", '  "item_number": "A-1"', "}"]}),
    ("email", "list.xlsx", excel(["Prices"], ["Item no.", "Price"], ["A-1", "£1,404.50"]), 3,
     {"kind": "table", "rows": [["Prices", ""], ["Item no.", "Price"], ["A-1", "£1,404.50"]]}),
    ("email_pdf", "list.pdf", pdf(), 1, {"kind": "page"}),
    ("email_scan", "Scan.PDF", pdf(), 1, {"kind": "page"}),
])
def test_a_source_shows_its_original_and_the_same_product_in_the_shared_format(
        client, tables, source, name, content, row, expected):
    shared = land(tables, source, name, content, row)
    body = client.get(f"/api/sources/{source}").json()
    assert body["original"] == {"file": f"101010_{name}", **expected}
    assert body["shared"] == shared
    page = client.get(f"/api/sources/{source}/page")
    if expected["kind"] == "page":
        assert (page.status_code, page.headers["content-type"]) == (200, "image/png")
        assert page.content.startswith(b"\x89PNG")
    else:
        assert page.status_code == 404


@pytest.mark.parametrize("source, name, content", [
    ("scrape", "page.html", ""), ("scrape", "page.html", "no such item"), ("scrape", "page.html", b"\xff\xfeA-1"),
    ("api", "page.json", "{"), ("api", "page.json", '{"items": []}'), ("email", "list.xlsx", b"broken"),
])
def test_an_unreadable_original_is_a_message_and_the_rest_still_shows(client, tables, source, name, content):
    shared = land(tables, source, name, content)
    response = client.get(f"/api/sources/{source}")
    assert response.status_code == 200
    assert response.json()["original"] == {"file": f"101010_{name}", "kind": "problem"}
    assert response.json()["shared"] == shared


def test_a_broken_pdf_gives_a_reason(client, tables):
    land(tables, "email_pdf", "list.pdf", b"%PDF broken")
    response = client.get("/api/sources/email_pdf/page")
    assert (response.status_code, response.json()["detail"]) == (422, "This PDF can't be shown.")


@pytest.mark.parametrize("key", [
    "originals/emails/abc.pdf", "originals/email_scan/../emails/abc.pdf", "originals/email/list.pdf",
    "catalogue/list.pdf", "rejected/list.pdf", "/etc/list.pdf"])
def test_only_a_sources_own_originals_are_read(client, tables, key):
    land(tables, "email_scan", "", pdf(), key=key)
    assert client.get("/api/sources/email_scan").json()["original"]["kind"] == "problem"
    assert client.get("/api/sources/email_scan/page").status_code == 404


def test_a_source_that_sent_nothing_has_no_sample(client):
    body = client.get("/api/sources/api").json()
    assert (body["original"], body["shared"]) == (None, None)
    assert client.get("/api/sources/api/page").status_code == 404


def test_a_missing_reject_file_is_reported(client):
    assert client.get("/api/sources/email").json()["unexplained"] == 3


def test_sources_count_accepted_rejected_and_failed(client):
    body = client.get("/api/sources").json()
    assert body["failed_messages"] == 2
    assert [(s["label"], s["accepted"], s["rejected"]) for s in body["sources"]] == [
        ("Email, spreadsheet", 9, 3), ("Email, scanned PDF", 1, 0)]


MATCHING = {
    "part": "practice", "products": 20, "automatic_matches": 10, "automatic_matches_right": 9,
    "automatic_matches_right_pct": 90.0, "products_with_a_match": 15, "matches_found": 9,
    "sent_to_a_person": 4, "hidden_match_wrongly_matched": 1,
}
SCANS = {
    "reader_a": {"correct": 3, "total": 4, "seconds_per_page": 1.5,
                 "fields": {"price": {"correct": 3, "total": 4}}},
    "reader_b": {"error": "not installed"},
}


def accuracy(client, text):
    with open(main.ACCURACY_FILE, "w") as f:
        f.write(text if isinstance(text, str) else json.dumps(text))
    response = client.get("/api/accuracy")
    assert response.status_code == 200
    return response.json()


def test_accuracy_without_a_file_is_not_measured(client):
    assert client.get("/api/accuracy").json() == {"matching": None, "scans": None, "problems": {}}


@pytest.mark.parametrize("value, file", [
    (None, "docs/accuracy.json"), ("", "docs/accuracy.json"),
    ("data/reports/accuracy.json", "data/reports/accuracy.json")])
def test_a_local_report_is_only_shown_when_it_is_named(monkeypatch, value, file):
    monkeypatch.delenv("ACCURACY_FILE", raising=False)
    if value is not None:
        monkeypatch.setenv("ACCURACY_FILE", value)
    assert load("dashboard/api/main").ACCURACY_FILE == str(ROOT / file)


def test_the_committed_accuracy_is_the_final_test_and_has_no_product_names(client, monkeypatch):
    monkeypatch.setattr(main, "ACCURACY_FILE", str(ROOT / "docs/accuracy.json"))
    body = client.get("/api/accuracy").json()
    assert body["problems"] == {}
    assert (body["matching"]["part"], body["matching"]["products"]) == ("final_test", 463)
    assert [(r["correct"], r["total"]) for r in body["matching"]["rates"]] == [
        (215, 215), (215, 365), (146, 463)]
    assert [sum(f["correct"] for f in reader["fields"]) for reader in body["scans"]] == [1021, 1075]
    report = json.loads((ROOT / "docs/accuracy.json").read_text())
    assert report["matching"].pop("part") == "final_test"
    assert all(type(n) in (int, float) for n in report["matching"].values())


def test_accuracy_shows_only_the_part_that_was_measured(client):
    body = accuracy(client, {"scans": SCANS})
    assert (body["matching"], body["problems"]) == (None, {})
    assert body["scans"][0] == {"name": "reader_a", "error": None, "seconds_per_page": 1.5,
                                "fields": [{"name": "price", "correct": 3, "total": 4}]}
    assert body["scans"][1]["error"] == "not installed"


def test_matching_accuracy_shows_three_rates_and_the_part(client):
    body = accuracy(client, {"matching": MATCHING})
    assert body["matching"] == {"part": "practice", "products": 20, "rates": [
        {"name": "automatic_matches_right", "correct": 9, "total": 10},
        {"name": "matches_found", "correct": 9, "total": 15},
        {"name": "sent_to_a_person", "correct": 4, "total": 20},
    ]}
    assert body["scans"] is None


def test_matching_accuracy_of_no_products(client):
    body = accuracy(client, {"matching": {k: v if k == "part" else 0 for k, v in MATCHING.items()}})
    assert [r["total"] for r in body["matching"]["rates"]] == [0, 0, 0]


@pytest.mark.parametrize("broken", [
    [], {}, "x", {**MATCHING, "part": None}, {**MATCHING, "products": "20"},
    {**MATCHING, "matches_found": 16}, {**MATCHING, "products": float("inf")},
])
def test_broken_matching_does_not_hide_the_scans(client, broken):
    body = accuracy(client, {"matching": broken, "scans": SCANS})
    assert body["matching"] is None
    assert [r["name"] for r in body["scans"]] == ["reader_a", "reader_b"]
    assert list(body["problems"]) == ["matching"]
    assert "accuracy.json" in body["problems"]["matching"]


@pytest.mark.parametrize("broken", [
    [], {"a": 1}, {"a": {"fields": {}}}, {"a": {"fields": {}, "seconds_per_page": float("nan")}},
    {"a": {"fields": {"price": {"total": 1}}, "seconds_per_page": 1}},
])
def test_broken_scans_do_not_hide_the_matching(client, broken):
    body = accuracy(client, {"matching": MATCHING, "scans": broken})
    assert body["matching"]["products"] == 20
    assert (body["scans"], list(body["problems"])) == (None, ["scans"])


@pytest.mark.parametrize("text", ["", "{", "[]"])
def test_an_unreadable_accuracy_file_says_so(client, text):
    body = accuracy(client, text)
    assert (body["matching"], body["scans"]) == (None, None)
    assert set(body["problems"]) == {"matching", "scans"}


def test_unreachable_tables_are_reported_not_hidden(client, monkeypatch):
    def unreachable(name):
        raise EndpointConnectionError(endpoint_url="http://localhost")
    monkeypatch.setattr(main.ddb, "Table", unreachable, raising=False)
    response = client.get("/api/overview")
    assert response.status_code == 503
    assert "can't be read" in response.json()["detail"]


def test_only_the_scan_of_a_scanned_product_is_served(client, tables):
    key = "originals/email_scan/2026-01-01/101010_a/1/Scan.PDF"
    others = ["originals/email/2026-01-01/list.pdf", "originals/email_scan/2026-01-01/list.json",
              "originals/email_scan/../email/list.pdf", "rejected/list.pdf", "list.pdf", "", None]
    main.s3.update({other: "secret" for other in others} | {key: b"%PDF"})

    def scan(source, original):
        tables["products"].put_item(product(10, source, original_file=original))
        return client.get("/api/scan", params={"product_id": "Acme#10"})

    response = scan("email_scan", key)
    assert (response.content, response.headers["content-type"]) == (b"%PDF", "application/pdf")
    assert [scan("email_scan", other).status_code for other in others] == [404] * len(others)
    assert scan("email", key).status_code == 404
    assert scan("email_scan", key.replace("_a", "_missing")).status_code == 404
    assert client.get("/api/scan", params={"product_id": "Acme#99"}).status_code == 404
