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
from test_missing_feeds import ROOT, load

INGESTED = tuple(json.loads(
    re.search(r"for_each = toset\((\[.*?\])\)", (ROOT / "infra" / "s3.tf").read_text()).group(1)))


@pytest.fixture
def s3(monkeypatch):
    boto3 = MagicMock()
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.delitem(sys.modules, "landing", raising=False)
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


def test_website_that_stays_down_stops_with_an_error_and_no_upload(s3, monkeypatch, tmp_path):
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        down = f"http://127.0.0.1:{closed.getsockname()[1]}/"
    with pytest.raises(SystemExit, match="could not read the supplier website"):
        load_scraper(monkeypatch, down).main()

    write_offers(tmp_path / "scrape.csv", offers(40, "scrape"))
    monkeypatch.setenv("SITE_OFFERS", str(tmp_path / "scrape.csv"))
    site = load("mocks/supplier_site/app")
    real_row = site._row
    monkeypatch.setattr(site, "_row", lambda product: 1 / 0 if product["item_number"] == "TST-30"
                        else real_row(product))
    with serve(site.app) as url, pytest.raises(SystemExit, match="500 Server Error"):
        load_scraper(monkeypatch, url).main()
    s3.put_object.assert_not_called()
