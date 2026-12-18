import csv
import json
import os
import sys
from decimal import Decimal

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sources", "scan_reader"))
import compare_scans
import make_scans
import read_scan
from scan_rows import build_rows

HEADING = "Item no. Description Unit price Pack size Pack price Weight kg\n"
GOOD = "OBS-0001 Desk Lamp 40 - DL40 14.85 20 297.00 1.240"
ITEMS = "\n1 items"


def one_row(line):
    rows, problems = build_rows([HEADING + line + ITEMS], "scan.pdf")
    assert problems == []
    return rows[0]


def cells(*values):
    return "".join(f"<fcel>{value}" for value in values) + "<nl>"


@pytest.fixture
def scan(monkeypatch, tmp_path):
    """Stand in for the PDF renderer, the model and Tesseract, and record what each was asked."""
    calls = {"pages": [b"one"], "loads": 0, "asked": [], "tesseract": []}

    def load():
        calls["loads"] += 1
        return lambda image: calls["asked"].append(image) or HEADING + GOOD + ITEMS

    def tesseract(images):
        calls["tesseract"] += images
        return [{"text": HEADING + GOOD + ITEMS, "seconds": 0.1} for _ in images], ""

    monkeypatch.setattr(read_scan, "ANSWER_DIR", str(tmp_path / "answers"))
    monkeypatch.setattr(read_scan, "render_pages", lambda path: calls["pages"])
    monkeypatch.setattr(read_scan, "_load_model", load)
    monkeypatch.setattr(read_scan, "_unload_model", lambda: None)
    monkeypatch.setattr(read_scan, "read_tesseract", tesseract)
    return calls


def no_model():
    raise ImportError("No module named 'mlx_vlm'")


def test_good_row_uses_the_shared_columns():
    assert one_row(GOOD) == {
        "supplier": "Oldbridge-Stores", "source": "email_scan", "item_number": "OBS-0001",
        "name": "Desk Lamp 40 - DL40", "brand": "", "price": "14.85", "currency": "GBP",
        "weight_kg": "1.240", "order_size": 20, "original_file": "scan.pdf", "original_row": 1,
        "needs_review": "false",
    }


@pytest.mark.parametrize("line", [
    "OBS-0001 Desk Lamp 11.85 20 297.00 1.240",
    "OBS-0001 Desk Lamp 14.85 70 297.00 1.240",
    "OBS-0001 Desk Lamp 14.85 20 291.00 1.240",
    "OBS-0001 Desk Lamp 14.85 20 29700 1.240",
    "OBS-0001 Desk Lamp 14.85 20 1.240",
    "OBS-0001 Desk Lamp 0.05 20 1.00 1.240",
    "OBS-0001 Desk Lamp 9014.85 20 180297.00 1.240",
    "OBS-OOO1 Desk Lamp 14.85 20 297.00 1.240",
    "OBS-0001 Desk Lamp 14.85 20 297.00 0.001",
    "OBS-0001 Desk Lamp 14.85 20 297.00 124.000",
])
def test_failed_check_needs_review(line):
    assert one_row(line)["needs_review"] == "true"


def test_prices_survive_stray_marks_and_thousands_separators():
    row = one_row("OBS-0001 Desk Lamp £1,014,85. 20| 20,297.00 1,240")
    assert (row["price"], row["needs_review"]) == ("1014.85", "false")


def test_repeated_item_number_needs_review():
    rows, _ = build_rows([GOOD + ITEMS, GOOD + ITEMS], "scan.pdf")
    assert [row["needs_review"] for row in rows] == ["true", "true"]


@pytest.mark.parametrize("smudge", ["", "AN ", "1485 ", "7:48 "])
def test_unreadable_unit_price_is_suggested_from_the_pack_price(smudge):
    row = one_row(f"OBS-0001 Desk Lamp {smudge}20 297.00 1.240")
    assert (row["price"], row["needs_review"]) == ("14.85", "true")


def test_price_that_cannot_be_worked_out_is_a_problem():
    rows, problems = build_rows([GOOD + "\nOBS-0002 Toaster ?? 10 ?? 0.985\n2 items"], "scan.pdf")
    assert [row["item_number"] for row in rows] == ["OBS-0001"]
    assert "unit price is unreadable" in problems[0].reason
    assert problems[0].row == {"original_file": "scan.pdf", "page": 1, "original_row": 2,
                               "text": "OBS-0002 Toaster ?? 10 ?? 0.985", "item_number": "OBS-0002",
                               "name": "Toaster ??", "price": "", "order_size": "10", "weight_kg": "0.985"}


@pytest.mark.parametrize("weight", ["", " ??", " 1240", " 1.24", " 0.000"])
def test_unreadable_weight_is_a_problem(weight):
    rows, problems = build_rows([f"OBS-0001 Desk Lamp 14.85 20 297.00{weight}{ITEMS}"], "scan.pdf")
    assert rows == []
    assert [p.reason for p in problems] == ["weight is unreadable"]


@pytest.mark.parametrize("line, reason", [
    ("OBS-0001 Desk Lamp 14.85 2O 297.00 1.240", "pack size is unreadable"),
    ("OBS-0001 Desk Lamp 14.85 297.00 1.240", "pack size is unreadable"),
    ("OBS-0001 14.85 20 297.00 1.240", "name is unreadable"),
])
def test_other_missing_values_are_problems(line, reason):
    rows, problems = build_rows([line + ITEMS], "scan.pdf")
    assert rows == []
    assert [p.reason for p in problems] == [reason]


def test_skipped_row_is_a_problem():
    rows, problems = build_rows([GOOD + "\n24items", GOOD], "scan.pdf")
    assert len(rows) == 2
    assert [p.reason for p in problems] == [
        "page 1 says it has 24 items, but the reader found 1",
        "page 2 says it has an unreadable number of items, but the reader found 1",
    ]


def test_garbled_line_after_the_first_row_is_a_problem():
    _, problems = build_rows([GOOD + "\n##x- Toas\n2 items"], "scan.pdf")
    assert problems[0].row["text"] == "##x- Toas"


@pytest.mark.parametrize("text", ["", " \n\f", "Oldbridge Stores - trade price list\n.. ~", "<fcel>~<nl>" * 50])
def test_blank_or_unreadable_page_gives_a_reason(text):
    rows, problems = build_rows([GOOD + ITEMS, text], "scan.pdf")
    assert len(rows) == 1
    assert [p.reason for p in problems] == ["page 2 is blank or unreadable: no product rows found"]


def test_table_cells_are_read_by_position():
    table = cells("Item no.", "Description", "Unit price", "Pack size", "Pack price", "Weight kg")
    table += cells("OBS-0001", "Desk Lamp", "14.85", "20", "297.00", "1.240")
    table += cells("OBS-0002", "Toaster", "10", "10", "184.00", "0.985", "")
    table += "<fcel>2 Items" + "<lcel>" * 5 + "<nl>"
    rows, problems = build_rows([table], "scan.pdf")
    assert problems == []
    assert [(r["name"], r["price"], r["needs_review"]) for r in rows] == [
        ("Desk Lamp", "14.85", "false"), ("Toaster", "18.40", "true")]


def test_saved_answer_is_reused_without_the_model(scan, monkeypatch):
    first = read_scan.read_scan("scan.pdf")
    monkeypatch.setattr(read_scan, "_load_model", no_model)
    assert read_scan.read_scan("scan.pdf") == first
    assert scan["asked"] == [b"one"]
    assert scan["tesseract"] == []


def test_changed_image_is_read_again(scan):
    read_scan.read_scan("scan.pdf")
    scan["pages"] = [b"one", b"two"]
    read_scan.read_scan("scan.pdf")
    assert scan["asked"] == [b"one", b"two"]


def test_no_model_and_no_saved_answer_uses_tesseract_and_says_so(scan, monkeypatch, capsys):
    read_scan.read_scan("scan.pdf")
    scan["pages"] = [b"one", b"two"]
    monkeypatch.setattr(read_scan, "_load_model", no_model)
    rows, _ = read_scan.read_scan("scan.pdf")
    assert len(rows) == 2
    assert scan["tesseract"] == [b"two"]
    output = capsys.readouterr().out
    assert "reading page 2 with Tesseract instead" in output
    assert "No module named 'mlx_vlm'" in output


def test_failed_answer_is_not_saved(scan, monkeypatch):
    def fail(image):
        raise RuntimeError("the answer was cut off")

    monkeypatch.setattr(read_scan, "_load_model", lambda: fail)
    read_scan.read_scan("scan.pdf")
    assert scan["tesseract"] == [b"one"]
    assert not os.path.exists(read_scan.ANSWER_DIR)


def test_the_reader_that_was_used_is_named(scan, monkeypatch, capsys):
    read_scan.read_scan("scan.pdf")
    assert f"scan.pdf: read 1 of 1 pages with {read_scan.MODEL}\n" in capsys.readouterr().out
    scan["pages"] = [b"one", b"two"]
    monkeypatch.setattr(read_scan, "_load_model", no_model)
    read_scan.read_scan("scan.pdf")
    output = capsys.readouterr().out
    assert f"read 1 of 2 pages with {read_scan.MODEL}\n" in output
    assert "read 1 of 2 pages with Tesseract\n" in output


def test_a_page_no_reader_could_read_is_a_problem(scan, monkeypatch):
    read_scan.read_scan("scan.pdf")
    scan["pages"] = [b"one", b"two"]
    monkeypatch.setattr(read_scan, "_load_model", no_model)
    monkeypatch.setattr(read_scan, "read_tesseract", lambda images: ([None], "Tesseract: crashed"))
    rows, problems = read_scan.read_scan("scan.pdf")
    assert len(rows) == 1
    assert problems[0].reason.startswith("page 2 wasn't read")


def test_no_reader_at_all_means_the_scan_is_waiting(scan, monkeypatch):
    monkeypatch.setattr(read_scan, "_load_model", no_model)
    monkeypatch.setattr(read_scan, "read_tesseract", lambda images: ([None], "Tesseract: not found"))
    with pytest.raises(read_scan.NoReaderError, match="waiting for a scan reader.*mlx_vlm.*Tesseract: not found"):
        read_scan.read_scan("scan.pdf")


def test_missing_tesseract_is_reported(monkeypatch):
    monkeypatch.setenv("PATH", "")
    answers, error = read_scan.read_tesseract([b"one", b"two"])
    assert answers == [None, None]
    assert error.startswith("Tesseract: ")


def test_broken_pdf_is_a_problem(scan, monkeypatch):
    def broken(path):
        raise RuntimeError("Failed to load document")

    monkeypatch.setattr(read_scan, "render_pages", broken)
    rows, problems = read_scan.read_scan("folder/scan.pdf")
    assert rows == []
    assert problems[0].reason == "the PDF can't be opened: Failed to load document"


def test_planned_pages_repeat_and_pack_prices_multiply():
    with open(make_scans.EXAMPLE_PRODUCTS, encoding="utf-8", newline="") as f:
        products = list(csv.DictReader(f))
    pages = make_scans.plan_pages(products)
    assert pages == make_scans.plan_pages(products)
    assert sum(len(page["rows"]) for page in pages) == len(products)
    for page in pages:
        assert page["smudged"] in [row["item_number"] for row in page["rows"]]
        for row in page["rows"]:
            assert Decimal(row["pack_price"]) == Decimal(row["price"]) * int(row["order_size"])


def test_score_counts_each_field():
    pages = [{"rows": [
        {"item_number": "OBS-0001", "name": "Desk Lamp", "price": "14.85", "order_size": "20", "pack_price": "297.00",
         "weight_kg": "1.240"},
        {"item_number": "OBS-0002", "name": "Toaster", "price": "18.40", "order_size": "10", "pack_price": "184.00",
         "weight_kg": "0.985"},
        {"item_number": "OBS-0003", "name": "Kettle", "price": "16.25", "order_size": "20", "pack_price": "325.00",
         "weight_kg": "1.130"},
    ]}]
    text = "OBS-0001 DeskLamp 14.85 20 297.00 1.240\nOBS-0802 Toaster AN 10 184.00 0.986"
    result = compare_scans.score(pages, [{"text": text, "seconds": 2.0}])
    correct = {field: count["correct"] for field, count in result["fields"].items()}
    assert correct == {"item_number": 1, "name": 0, "price": 1, "order_size": 2, "pack_price": 2, "weight_kg": 1}
    assert (result["correct"], result["total"], result["seconds_per_page"]) == (7, 18, 2.0)
    assert result["name, ignoring spaces"] == {"correct": 1, "total": 3}


def test_report_keeps_other_keys_and_the_table_shows_its_numbers(monkeypatch, tmp_path):
    report = tmp_path / "reports" / "accuracy.json"
    monkeypatch.setattr(compare_scans, "REPORT", str(report))
    fields = {field: {"correct": 1, "total": 2} for field in compare_scans.FIELDS}
    scans = {"tesseract": {"correct": 5, "total": 10, "fields": fields,
                           "name, ignoring spaces": {"correct": 2, "total": 2}, "seconds_per_page": 0.4},
             "model": {"error": "It didn't load."}}
    compare_scans.save({})
    report.write_text(json.dumps({"matching": {"score": 1}, "scans": {"old": 1}}))
    compare_scans.save(scans)
    saved = json.loads(report.read_text())
    assert saved == {"matching": {"score": 1}, "scans": scans}
    table = compare_scans.table(saved["scans"])
    assert "5/10 (50.0%)" in table and "2/2 (100.0%)" in table and "0.40" in table
    assert "model wasn't scored. It didn't load." in table
