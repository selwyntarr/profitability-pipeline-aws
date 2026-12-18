"""Turn a reader's text into price-list rows and check each one against its pack price."""

import os
import re
import sys
from collections import Counter
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared"))
from pipeline_shared.models import Reject

SUPPLIER, SOURCE, CURRENCY = "Oldbridge-Stores", "email_scan", "GBP"
PRICE_RANGE = (Decimal("0.10"), Decimal("5000"))
FIELDS = ["item_number", "name", "price", "order_size", "pack_price"]

ITEM_NUMBER = re.compile(r"[A-Z]{3}-\d{4}")
MONEY = re.compile(r"(\d+|\d{1,3}(?:[.,]\d{3})+)[.,](\d{2})")
CELL = re.compile(r"<[fel]cel>")
EDGES = " £|.,;:'\"‘’“”_-"


def _money(text: str) -> Decimal | None:
    match = MONEY.fullmatch(text.strip(EDGES))
    if not match:
        return None
    value = Decimal(f"{re.sub('[.,]', '', match[1])}.{match[2]}")
    return value or None


def _size(text: str) -> int | None:
    text = text.strip(EDGES)
    return int(text) or None if re.fullmatch(r"[0-9]{1,6}", text) else None


def _split_line(line: str) -> list[str]:
    item_number, *rest = line.split()
    pack_price = order_size = price = ""
    if rest and (_money(rest[-1]) or (len(rest) > 1 and _size(rest[-2]))):
        pack_price = rest.pop()
    if rest and (_size(rest[-1]) or (len(rest) > 1 and not _money(rest[-1]) and _money(rest[-2]))):
        order_size = rest.pop()
    if rest and _money(rest[-1]):
        price = rest.pop()
    return [item_number, " ".join(rest), price, order_size, pack_price]


def parse_page(text: str) -> list[dict]:
    """Return every table row on a page; a value that isn't clear is None."""
    rows = []
    for line in text.replace("<nl>", "\n").splitlines():
        cells = [cell.strip() for cell in CELL.split(line)[1:]]
        line = " ".join(CELL.sub(" ", line).split())
        if not re.search(r"\w", line):
            continue
        if len(cells) != len(FIELDS):
            cells = _split_line(line)
        item_number = cells[0].strip(EDGES)
        if not rows and not ITEM_NUMBER.fullmatch(item_number) and not any(map(_money, cells[2:])):
            continue
        rows.append({
            "item_number": item_number,
            "name": " ".join(cells[1].split()),
            "price": _money(cells[2]),
            "order_size": _size(cells[3]),
            "pack_price": _money(cells[4]),
            "text": line,
        })
    return rows


def check_row(row: dict) -> tuple[Decimal | None, bool]:
    """Return the unit price to use, if there is one, and whether a person should check the row."""
    price, size, pack_price = row["price"], row["order_size"], row["pack_price"]
    if price is None:
        if size and pack_price:
            price = (pack_price / size).quantize(Decimal("0.01")) or None
        return price, True
    clear = (
        size and pack_price == price * size
        and PRICE_RANGE[0] <= price <= PRICE_RANGE[1]
        and ITEM_NUMBER.fullmatch(row["item_number"]) and row["name"]
    )
    return price, not clear


def build_rows(texts: list[str | None], original_file: str) -> tuple[list[dict], list[Reject]]:
    """Turn the text of each page into shared-format rows, and problems with a reason.

    A page whose text is None was never read, and gives neither."""
    pages = [None if text is None else parse_page(text) for text in texts]
    seen = Counter(row["item_number"] for page in pages for row in page or [])
    rows, problems, position = [], [], 0
    for number, page in enumerate(pages, 1):
        if page == []:
            problems.append(Reject(SOURCE, f"page {number} is blank or unreadable: no product rows found",
                                   {"original_file": original_file, "page": number}))
        for row in page or []:
            position += 1
            price, needs_review = check_row(row)
            if price is None:
                problems.append(Reject(
                    SOURCE, "unit price is unreadable and can't be worked out from the pack price",
                    {"original_file": original_file, "page": number, "original_row": position,
                     "text": row["text"]}))
                continue
            rows.append({
                "supplier": SUPPLIER,
                "source": SOURCE,
                "item_number": row["item_number"],
                "name": row["name"],
                "brand": "",
                "price": str(price),
                "currency": CURRENCY,
                "weight_kg": "",
                "order_size": row["order_size"] or "",
                "original_file": original_file,
                "original_row": position,
                "needs_review": "true" if needs_review or seen[row["item_number"]] > 1 else "false",
            })
    return rows, problems
