"""Reads the price lists that suppliers attach to their emails.

Each reader returns the products it found, and raises ValueError with a reason
when the whole file can't be used.
"""

import io
import re

import openpyxl
import pdfplumber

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


def read_excel(content: bytes) -> list[dict]:
    """Read every sheet that has the headings; original_row is the row in the sheet."""
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
    except Exception as exc:
        raise ValueError(f"the Excel file can't be opened: {type(exc).__name__}: {exc}") from exc
    return _checked([
        product for sheet in workbook.worksheets
        for product in _products(enumerate(sheet.iter_rows(values_only=True), 1))
    ])


def read_pdf(content: bytes) -> list[dict]:
    """Read a table that runs over several pages; original_row counts its products from 1."""
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            scanned = [page.page_number for page in pdf.pages if page.images and not page.chars]
            has_text = any(page.chars for page in pdf.pages)
            rows = [row for page in pdf.pages for table in page.extract_tables() for row in table]
    except Exception as exc:
        raise ValueError(f"the PDF can't be opened: {type(exc).__name__}: {exc}") from exc
    if scanned or not has_text:
        raise ValueError("the PDF is a scan with no text, and is waiting for a scan reader")
    products = _products((None, [" ".join((cell or "").split()) for cell in row]) for row in rows)
    return _checked([{**product, "original_row": i} for i, product in enumerate(products, 1)])
