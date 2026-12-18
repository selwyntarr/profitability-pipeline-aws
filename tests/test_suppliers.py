import csv
import json
import re
import socket
import sys
import threading
import time
from contextlib import contextmanager
from unittest.mock import MagicMock

import pytest
import uvicorn

from pipeline_shared import normalize
from test_missing_feeds import ROOT, SENT, load

INGESTED = tuple(json.loads(
    re.search(r"for_each = toset\((\[.*?\])\)", (ROOT / "infra" / "s3.tf").read_text()).group(1)))


@pytest.fixture
def s3(monkeypatch):
    boto3 = MagicMock()
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.delitem(sys.modules, "landing", raising=False)
    monkeypatch.setenv("RAW_BUCKET", "raw")
    monkeypatch.setattr(sys, "path", [str(ROOT / "sources" / "file_drop"), *sys.path])
    return boto3.client.return_value


def uploads(s3):
    return [(c.kwargs["Key"], c.kwargs["Body"]) for c in s3.put_object.call_args_list]


def ingest(s3):
    """Parse what the S3 trigger would pass on, after checking it was uploaded last."""
    landed = uploads(s3)
    key, body = landed[-1]
    assert [k for k, _ in landed if k.startswith(INGESTED)] == [key]
    assert all(k.startswith("originals/") for k, _ in landed[:-1])
    return *normalize.parse(key.split("/")[0], body.decode()), dict(landed[:-1])


@contextmanager
def serve(app):
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "the mock did not start"
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/"
    finally:
        server.should_exit = True
        thread.join()


def offers(count, source):
    return [{
        "supplier": "Test-Supplier", "source": source, "item_number": f"TST-{n}",
        "name": f'Widget & <Co> 24" no. {n}', "brand": "Acme", "price": "1404.37",
        "currency": "USD", "weight_kg": "0.457", "order_size": "50",
        "original_file": "feed", "original_row": n, "needs_review": "false",
    } for n in range(1, count + 1)]


def write_offers(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, normalize.COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def load_scraper(monkeypatch, url):
    scraper = load("sources/scraper/scrape")
    monkeypatch.setattr(scraper, "SITE_URL", url)
    monkeypatch.setattr(scraper, "DELAY_S", 0)
    return scraper


def load_poller(monkeypatch, url):
    monkeypatch.setenv("SUPPLIER_API_URL", url.rstrip("/"))
    poller = load("lambdas/api_poller/handler")
    monkeypatch.setattr(poller.time, "sleep", lambda seconds: None)
    return poller


def test_website_products_land_and_the_one_without_a_price_is_rejected(s3, monkeypatch, tmp_path):
    write_offers(tmp_path / "scrape.csv", offers(40, "scrape"))
    monkeypatch.setenv("SITE_OFFERS", str(tmp_path / "scrape.csv"))
    with serve(load("mocks/supplier_site/app").app) as url:
        load_scraper(monkeypatch, url).main()

    records, rejects, originals = ingest(s3)
    assert [r.product_id for r in records] == [f"Northgate-Web#TST-{n}" for n in range(1, 41)]
    assert {(r.unit_cost_original, r.currency_original, r.weight_kg, r.moq) for r in records} == {
        (1404.37, "GBP", 0.457, 50)}
    assert records[0].name == 'Widget & <Co> 24" no. 1'
    assert [(r.reason, r.row["name"]) for r in rejects] == [
        ("missing price", "Made-up product with no price")]
    assert len(originals) == 3
    for record in records:
        rows = re.findall("<tr><td.*", originals[record.original_file].decode())
        assert f">{record.product_id.split('#')[1]}<" in rows[record.original_row - 1]


def test_api_failure_is_retried_once_per_run_without_losing_or_doubling_products(
        s3, monkeypatch, tmp_path):
    (tmp_path / "feed.json").write_text(json.dumps(offers(198, "api")))
    monkeypatch.setenv("API_FEED", str(tmp_path / "feed.json"))
    with serve(load("mocks/supplier_api/app").app) as url:
        poller = load_poller(monkeypatch, url)
        for _ in range(2):
            s3.reset_mock()
            reply = poller.handler({}, None)
            assert reply["pulled"] == 198
            assert reply["retried"] == ["page 2: HTTP Error 503: Service Unavailable"]
            records, rejects, originals = ingest(s3)
            assert [r.product_id for r in records] == [f"Bluewave-Global#TST-{n}" for n in range(1, 199)]
            assert rejects == []
            assert {(r.source, r.brand, r.unit_cost_original, r.currency_original, r.weight_kg, r.moq,
                     r.needs_review) for r in records} == {("api", "Acme", 1404.37, "USD", 0.457, 50, False)}
            for record in records:
                item = json.loads(originals[record.original_file])["items"][record.original_row - 1]
                assert record.product_id.endswith(f"#{item['sku']}")


@pytest.mark.parametrize("field, reason", [
    ("sku", "missing item_number"), ("title", "missing name"), ("unit_price", "missing price"),
    ("currency", "missing currency"), ("weight_kg", "missing weight_kg"),
    ("min_order_qty", "missing order_size")])
def test_an_api_product_without_a_field_is_rejected_with_a_reason(s3, monkeypatch, field, reason):
    poller = load_poller(monkeypatch, "http://supplier/")
    broken = {k: v for k, v in SENT.items() if k != field}
    body = json.dumps({"items": [broken, {**SENT, "sku": "A-2"}], "total": 2, "has_more": False})
    monkeypatch.setattr(poller, "_fetch_page", lambda *args: body.encode())
    assert poller.handler({}, None)["pulled"] == 2
    records, rejects, _ = ingest(s3)
    assert [r.product_id for r in records] == ["Bluewave-Global#A-2"]
    assert [(r.reason, r.row["original_row"]) for r in rejects] == [(reason, "1")]


def test_file_drop_reads_decimal_commas_and_counts_the_repeated_row_once(s3, monkeypatch, tmp_path):
    write_offers(tmp_path / "file_drop.csv", offers(2, "file_drop"))
    make_drop, read_drop = load("sources/file_drop/make_drop"), load("sources/file_drop/read_drop")
    monkeypatch.setattr(make_drop, "OFFERS", str(tmp_path / "file_drop.csv"))
    monkeypatch.setattr(make_drop, "DROP", str(tmp_path / "drop" / "offers.csv"))
    make_drop.main()
    dropped = (tmp_path / "drop" / "offers.csv").read_bytes()
    assert dropped.count(b";1.234,50;EUR;0,5;10") == 2
    read_drop.main(make_drop.DROP)

    records, rejects, originals = ingest(s3)
    assert [(r.product_id, r.unit_cost_original, r.currency_original, r.weight_kg, r.original_row)
            for r in records] == [
        ("Lindenhof-Handel#TST-1", 1404.37, "USD", 0.457, 1),
        ("Lindenhof-Handel#TST-2", 1404.37, "USD", 0.457, 2),
        ("Lindenhof-Handel#LDH-9999", 1234.50, "EUR", 0.5, 3)]
    [(original, content)] = originals.items()
    assert content == dropped
    assert {r.original_file for r in records} == {original}
    assert [(r.reason, r.row["original_row"]) for r in rejects] == [
        (f"repeats the item in row 3 of {original}", "4")]


HEADER = "item_number;name;brand;price;currency;weight_kg;order_size\n"
GOOD = "A-1;Widget;;1.234,50;EUR;0,5;10\n"


@pytest.mark.parametrize("content, reason", [
    (None, "No such file"),
    (b"", "expected the columns"),
    (HEADER.encode(), "no products"),
    ((HEADER + GOOD).replace(";", ",").encode(), "expected the columns"),
    ((HEADER + GOOD + "A-2;Widget;;1,50\n").encode(), "row 2 has the wrong number of columns"),
    ((HEADER + GOOD + "A-2;Widget;;1.50;EUR;0,5;10\n").encode(), "row 2: '1.50' is not written like"),
    ((HEADER + GOOD + "A-2;Widget;;1,50;EUR;0.457;10\n").encode(), "row 2: '0.457' is not written like"),
    ((HEADER + GOOD + 'A-2;"Widget;;1,50;EUR;0,5;10\n').encode(), "unexpected end of data"),
    ((HEADER + GOOD + "A-2;Käse;;1,50;EUR;0,5;10\n").encode("latin-1"), "can't decode"),
])
def test_unusable_drop_file_is_refused_whole(s3, tmp_path, content, reason):
    path = tmp_path / "offers.csv"
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(SystemExit) as stop:
        load("sources/file_drop/read_drop").main(str(path))
    assert reason in stop.value.code and "Nothing was uploaded" in stop.value.code
    s3.put_object.assert_not_called()


def test_website_or_api_that_stays_down_stops_with_an_error_and_no_upload(s3, monkeypatch, tmp_path):
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        down = f"http://127.0.0.1:{closed.getsockname()[1]}/"
    with pytest.raises(SystemExit, match="could not read the supplier website"):
        load_scraper(monkeypatch, down).main()
    with pytest.raises(RuntimeError, match="supplier API page 1 failed, attempt 3 of 3"):
        load_poller(monkeypatch, down).handler({}, None)

    write_offers(tmp_path / "scrape.csv", offers(40, "scrape"))
    monkeypatch.setenv("SITE_OFFERS", str(tmp_path / "scrape.csv"))
    site = load("mocks/supplier_site/app")
    real_row = site._row
    monkeypatch.setattr(site, "_row", lambda product: 1 / 0 if product["item_number"] == "TST-30"
                        else real_row(product))
    with serve(site.app) as url, pytest.raises(SystemExit, match="500 Server Error"):
        load_scraper(monkeypatch, url).main()

    (tmp_path / "feed.json").write_text(json.dumps(offers(198, "api")))
    monkeypatch.setenv("API_FEED", str(tmp_path / "feed.json"))
    monkeypatch.setenv("CHUNK_ROWS", "50")
    api = load("mocks/supplier_api/app")
    monkeypatch.setattr(api, "failed_runs", MagicMock(__contains__=lambda self, run: False))
    with serve(api.app) as url, pytest.raises(RuntimeError, match="page 2 failed, attempt 3 of 3"):
        load_poller(monkeypatch, url).handler({}, None)
    with serve(api.app) as url, pytest.raises(RuntimeError, match="page 1 failed, attempt 1 of 3.*401"):
        monkeypatch.setenv("SUPPLIER_API_KEY", "wrong-key")
        load_poller(monkeypatch, url).handler({}, None)
    s3.put_object.assert_not_called()
