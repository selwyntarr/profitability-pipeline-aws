import importlib.util
import sys
import urllib.parse
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from pipeline_shared import normalize

HANDLER = Path(__file__).parents[1] / "lambdas" / "profitability" / "handler.py"


@pytest.fixture
def handler(monkeypatch):
    for name in ("boto3", "boto3.dynamodb", "boto3.dynamodb.types"):
        monkeypatch.setitem(sys.modules, name, MagicMock())
    spec = importlib.util.spec_from_file_location("profitability_handler", HANDLER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_suppliers_sharing_an_item_number_keep_separate_ids(handler, monkeypatch):
    rows = "".join(
        f"{supplier},api,SAME 1,Widget,,4.20,USD,0.3,100,list.csv,1,false\n"
        for supplier in ("First", "Second"))
    records, rejects = normalize.parse("api", ",".join(normalize.COLUMNS) + "\n" + rows)
    assert not rejects
    looked_up = []
    monkeypatch.setattr(handler, "_get_json", lambda url: looked_up.append(
        urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["ean"][0]))

    items = [handler.score_product(record.to_item()) for record in records]

    expected = ["First#SAME 1", "Second#SAME 1"]
    assert [i["ean"] for i in items] == expected
    assert [i["product_id"] for i in items] == expected
    assert looked_up == expected
