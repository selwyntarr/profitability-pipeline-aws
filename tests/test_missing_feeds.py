import importlib.util
import json
import sys
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).parents[1]
PRODUCT = {
    "supplier": "Bluewave-Global", "source": "api", "item_number": "A-1", "name": "Widget",
    "brand": "Acme", "price": "4.20", "currency": "USD", "weight_kg": 0.5, "order_size": 10,
    "original_file": "api_feed.json", "original_row": 1, "needs_review": "false",
}
SENT = {"sku": "A-1", "title": "Widget", "manufacturer": "Acme", "unit_price": "4.20",
        "currency": "USD", "weight_kg": 0.5, "min_order_qty": 10}


def load(path):
    spec = importlib.util.spec_from_file_location(path.replace("/", "_"), ROOT / f"{path}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_poller_fails_and_lands_nothing_when_the_feed_is_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "boto3", MagicMock())
    monkeypatch.setenv("RAW_BUCKET", "raw")
    poller = load("lambdas/api_poller/handler")

    def urlopen(*args, **kwargs):
        raise urllib.error.HTTPError("http://supplier", 503, "feed not found", None, None)

    monkeypatch.setattr(poller.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(poller.time, "sleep", lambda seconds: None)
    with pytest.raises(RuntimeError, match="attempt 3 of 3: HTTP Error 503"):
        poller.handler({}, None)
    poller.s3.put_object.assert_not_called()


@pytest.mark.parametrize("path, variable, feed, call", [
    ("mocks/supplier_api/app", "API_FEED", [PRODUCT],
     lambda app: app.products(1, 50, app.API_KEY)["items"]),
    ("mocks/keepa/app", "KEEPA_SEED", {"A#1": {"price_gbp": 12.5}},
     lambda app: app.product("A#1")["price_gbp"]),
])
def test_mock_returns_503_until_its_feed_exists(tmp_path, monkeypatch, path, variable, feed, call):
    fastapi = pytest.importorskip("fastapi")
    feed_path = tmp_path / "feed.json"
    monkeypatch.setenv(variable, str(feed_path))
    app = load(path)
    with pytest.raises(fastapi.HTTPException) as error:
        call(app)
    assert error.value.status_code == 503
    feed_path.write_text(json.dumps(feed))
    assert call(app) == ([SENT] if isinstance(feed, list) else 12.5)
