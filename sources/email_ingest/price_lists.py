"""Reads the price lists that suppliers attach to their emails.

Each reader returns the source, the products it found and any problems outside
the rows. It raises ValueError with a reason when the whole file can't be used.
"""

import io
import os
import re
import sys
import tempfile

import openpyxl
import pdfplumber

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scan_reader"))
from read_scan import read_scan

Read = tuple[str, list[dict], list[str]]
HEADINGS = {
    "item_number": "Item no.",
    "name": "Description",
    "brand": "Brand",
    "price": "Unit price",
    "weight_kg": "Weight kg",
    "order_size": "Minimum order",
}
PRICE = re.compile(r"(?:£|GBP)?\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*(?:GBP)?")


def _text(cell) -> str:
    if isinstance(cell, float) and cell.is_integer():
        cell = int(cell)
    return "" if cell is None else str(cell).strip()


def _price(text: str) -> str:
    """Turn £1,234.50 into 1234.50, and leave anything else for ingest to reject."""
    match = PRICE.fullmatch(text)
    return match[1].replace(",", "") + (match[2] or "") if match else text


def _products(rows) -> list[dict]:
    """Return the numbered rows below the headings, skipping blank rows and repeated headings."""
    wanted = [heading.lower() for heading in HEADINGS.values()]
    columns, products = None, []
    for number, cells in rows:
        texts = [_text(cell) for cell in cells]
        lowered = [text.lower() for text in texts]
        if all(heading in lowered for heading in wanted):
            columns = [lowered.index(heading) for heading in wanted]
        elif columns and any(texts):
            values = [texts[i] if i < len(texts) else "" for i in columns]
            product = dict(zip(HEADINGS, values))
            products.append({**product, "price": _price(product["price"]), "original_row": number})
    return products


def _checked(products: list[dict]) -> list[dict]:
    if not products:
        raise ValueError(f"no products found under the headings {', '.join(HEADINGS.values())}")
    return products


def read_excel(content: bytes) -> Read:
    """Read every sheet that has the headings; original_row is the row in the sheet."""
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
    except Exception as exc:
        raise ValueError(f"the Excel file can't be opened: {type(exc).__name__}: {exc}") from exc
    return "email", _checked([
        product for sheet in workbook.worksheets
        for product in _products(enumerate(sheet.iter_rows(values_only=True), 1))
    ]), []


def _read_scanned(content: bytes) -> Read:
    """Read a scan. A row with an unreadable value is kept for ingest to reject."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "scan.pdf")
        with open(path, "wb") as f:
            f.write(content)
        products, problems = read_scan(path)
    unusable = [problem.row for problem in problems if "original_row" in problem.row]
    others = [problem.reason for problem in problems if "original_row" not in problem.row]
    columns = [*HEADINGS, "original_row", "needs_review"]
    products = [{column: row.get(column, "") for column in columns}
                for row in [*products, *({**row, "needs_review": "true"} for row in unusable)]]
    if not products:
        raise ValueError("; ".join(others))
    return "email_scan", sorted(products, key=lambda product: product["original_row"]), others


def read_pdf(content: bytes) -> Read:
    """Read a table that runs over several pages, or a scan; original_row counts products from 1."""
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            scanned = [page.page_number for page in pdf.pages if page.images and not page.chars]
            has_text = any(page.chars for page in pdf.pages)
            rows = [row for page in pdf.pages for table in page.extract_tables() for row in table]
    except Exception as exc:
        raise ValueError(f"the PDF can't be opened: {type(exc).__name__}: {exc}") from exc
    if not has_text:
        return _read_scanned(content)
    if scanned:
        raise ValueError("the PDF mixes pages of text with scanned pages")
    products = _products((None, [" ".join((cell or "").split()) for cell in row]) for row in rows)
    return "email_pdf", _checked([
        {**product, "original_row": i} for i, product in enumerate(products, 1)]), []
