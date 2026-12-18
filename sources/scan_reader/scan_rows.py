"""Turn a reader's text into price-list rows and check each one against its page."""

import os
import re
import sys
from collections import Counter
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared"))
from pipeline_shared.models import Reject

SUPPLIER, SOURCE, CURRENCY = "Oldbridge-Stores", "email_scan", "GBP"
PRICE_RANGE = (Decimal("0.10"), Decimal("5000"))
WEIGHT_RANGE = (Decimal("0.010"), Decimal("100"))
FIELDS = ["item_number", "name", "price", "order_size", "pack_price", "weight_kg"]
REQUIRED = {"item_number": "item number", "name": "name", "order_size": "pack size", "weight_kg": "weight"}

ITEM_NUMBER = re.compile(r"[A-Z]{3}-\d{4}")
MONEY = re.compile(r"(\d+|\d{1,3}(?:[.,]\d{3})+)[.,](\d{2})")
WEIGHT = re.compile(r"(\d{1,4})[.,](\d{3})")
ITEM_COUNT = re.compile(r"(\d+) ?items", re.IGNORECASE)
CELL = re.compile(r"<[felux]cel>")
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


def _weight(text: str) -> Decimal | None:
    match = WEIGHT.fullmatch(text.strip(EDGES))
    return Decimal(f"{match[1]}.{match[2]}") or None if match else None


def _split_line(line: str) -> list[str]:
    item_number, *rest = line.split()
    weight = pack_price = order_size = price = ""
    if rest and (_weight(rest[-1]) or (len(rest) > 2 and _money(rest[-2]) and _size(rest[-3]))):
        weight = rest.pop()
    if rest and (_money(rest[-1]) or (len(rest) > 1 and _size(rest[-2]))):
        pack_price = rest.pop()
    if rest and (_size(rest[-1]) or (len(rest) > 1 and not _money(rest[-1]) and _money(rest[-2]))):
        order_size = rest.pop()
    if rest and _money(rest[-1]):
        price = rest.pop()
    return [item_number, " ".join(rest), price, order_size, pack_price, weight]


def parse_page(text: str) -> tuple[list[dict], int | None]:
    """Return a page's table rows and its printed item count; a value that isn't clear is None."""
    rows, item_count = [], None
    for line in text.replace("<nl>", "\n").splitlines():
        cells = [cell.strip() for cell in CELL.split(line)[1:]]
        line = " ".join(CELL.sub(" ", line).split())
        if not re.search(r"\w", line):
            continue
        if count := ITEM_COUNT.fullmatch(line):
            item_count = int(count[1])
            continue
        if not any(cells[len(FIELDS):]):
            cells = cells[:len(FIELDS)]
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
            "weight_kg": _weight(cells[5]),
            "text": line,
        })
    return rows, item_count


def suggest_price(row: dict) -> Decimal | None:
    if not row["order_size"] or not row["pack_price"]:
        return None
    return (row["pack_price"] / row["order_size"]).quantize(Decimal("0.01")) or None


def passes_check(row: dict) -> bool:
    """Check a row that has a size and weight against its pack price and the sensible ranges."""
    return bool(
        row["price"] and row["pack_price"] == row["price"] * row["order_size"]
        and PRICE_RANGE[0] <= row["price"] <= PRICE_RANGE[1]
        and WEIGHT_RANGE[0] <= row["weight_kg"] <= WEIGHT_RANGE[1]
        and ITEM_NUMBER.fullmatch(row["item_number"])
    )


def build_rows(texts: list[str | None], original_file: str) -> tuple[list[dict], list[Reject]]:
    """Turn the text of each page into shared-format rows, and problems with a reason.

    A page whose text is None was never read, and gives neither."""
    pages = [None if text is None else parse_page(text) for text in texts]
    seen = Counter(row["item_number"] for page in pages if page for row in page[0])
    rows, problems, position = [], [], 0
    for number, page in enumerate(pages, 1):
        if page is None:
            continue
        page_rows, item_count = page
        if not page_rows:
            problems.append(Reject(SOURCE, f"page {number} is blank or unreadable: no product rows found",
                                   {"original_file": original_file, "page": number}))
        elif item_count != len(page_rows):
            problems.append(Reject(
                SOURCE, f"page {number} says it has {item_count or 'an unreadable number of'} items, "
                f"but the reader found {len(page_rows)}", {"original_file": original_file, "page": number}))
        for row in page_rows:
            position += 1
            reasons = [f"{label} is unreadable" for field, label in REQUIRED.items() if not row[field]]
            price = row["price"] or suggest_price(row)
            if price is None:
                reasons.append("unit price is unreadable and can't be worked out from the pack price")
            if reasons:
                problems.append(Reject(
                    SOURCE, "; ".join(reasons),
                    {"original_file": original_file, "page": number, "original_row": position,
                     "text": row["text"], "price": str(price or ""),
                     **{field: str(row[field] or "") for field in REQUIRED}}))
                continue
            needs_review = seen[row["item_number"]] > 1 or not passes_check(row)
            rows.append({
                "supplier": SUPPLIER,
                "source": SOURCE,
                "item_number": row["item_number"],
                "name": row["name"],
                "brand": "",
                "price": str(price),
                "currency": CURRENCY,
                "weight_kg": str(row["weight_kg"]),
                "order_size": row["order_size"],
                "original_file": original_file,
                "original_row": position,
                "needs_review": "true" if needs_review else "false",
            })
    return rows, problems
