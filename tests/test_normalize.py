import csv
import io

import pytest

from pipeline_shared import normalize

GOOD = {
    "supplier": "Test-Supplier", "source": "api", "item_number": "TST-1",
    "name": "Widget, 24\" wide", "brand": "Acme", "price": "4.20", "currency": "USD",
    "weight_kg": "0.3", "order_size": "100", "original_file": "list.csv",
    "original_row": "7", "needs_review": "false",
}


def to_csv(*rows):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=normalize.COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def test_good_row_keeps_every_value():
    records, rejects = normalize.parse("api", to_csv({**GOOD, "needs_review": "true"}))
    assert rejects == []
    item = records[0].to_item()
    item.pop("ingested_at")
    assert item == {
        "product_id": "Test-Supplier#TST-1", "name": "Widget, 24\" wide", "brand": "Acme",
        "supplier": "Test-Supplier", "source": "api", "unit_cost_gbp": round(4.20 * 0.79, 4),
        "currency_original": "USD", "unit_cost_original": 4.2, "weight_kg": 0.3, "moq": 100,
        "original_file": "list.csv", "original_row": 7, "needs_review": True,
    }


@pytest.mark.parametrize("change, reason", [
    ({"name": " "}, "missing name"),
    ({"price": "0"}, "price must be between"),
    ({"price": "call us"}, "price is not a number: 'call us'"),
    ({"price": "nan"}, "price must be between"),
    ({"price": "inf"}, "price must be between"),
    ({"price": ""}, "missing price"),
    ({"currency": "XYZ"}, "unknown currency"),
    ({"item_number": ""}, "missing item_number"),
    ({"weight_kg": ""}, "missing weight_kg"),
    ({"order_size": "1.5"}, "order_size is not a number"),
    ({"needs_review": "maybe"}, "needs_review must be true or false"),
])
def test_bad_row_is_rejected_and_the_others_go_through(change, reason):
    bad = {**GOOD, **change}
    last = {**GOOD, "item_number": "TST-2"}
    records, rejects = normalize.parse("api", to_csv(GOOD, bad, last))
    assert [r.product_id for r in records] == ["Test-Supplier#TST-1", "Test-Supplier#TST-2"]
    assert len(rejects) == 1
    assert reason in rejects[0].reason
    assert rejects[0].row == bad


def test_malformed_lines_are_rejected_without_raising():
    text = to_csv(GOOD) + "### PRICES VALID UNTIL FRIDAY ###\n" + "x" * 200_000 + "\n"
    text += to_csv({**GOOD, "item_number": "TST-2"}).splitlines()[1] + ",extra\n"
    records, rejects = normalize.parse("email", text)
    assert len(records) == 1
    assert [r.reason.split(" (")[0] for r in rejects] == [
        "wrong number of columns", "field larger than field limit", "wrong number of columns"]


def test_file_in_another_format_is_rejected_with_the_missing_columns():
    records, rejects = normalize.parse("email", "sku,title\n1,Widget\n")
    assert records == []
    assert rejects[0].reason.startswith("missing columns: supplier")


def test_repeated_item_is_kept_once_and_reported():
    other_supplier = {**GOOD, "supplier": "Other-Supplier"}
    repeat = {**GOOD, "price": "9.99", "original_row": "8"}
    records, rejects = normalize.parse("api", to_csv(GOOD, other_supplier, repeat))
    assert [(r.product_id, r.unit_cost_original) for r in records] == [
        ("Test-Supplier#TST-1", 4.2), ("Other-Supplier#TST-1", 4.2)]
    assert [(r.reason, r.row) for r in rejects] == [
        ("repeats the item in row 7 of list.csv", repeat)]
