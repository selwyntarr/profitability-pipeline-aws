"""Shared supplier CSV format → canonical product records.

Every source lands CSVs with the same COLUMNS, documented in docs/reference.md.
parse returns (records, rejects) and never raises on a bad row.
"""

import csv
import io
from datetime import datetime, timezone

from . import fx
from .models import CanonicalProduct, Reject

COLUMNS = [
    "supplier", "source", "item_number", "name", "brand", "price", "currency",
    "weight_kg", "order_size", "original_file", "original_row", "needs_review",
]


def _text(row: dict, column: str) -> str:
    value = row[column].strip()
    if not value:
        raise ValueError(f"missing {column}")
    return value


def _number(row: dict, column: str, kind, low, high):
    value = _text(row, column)
    try:
        number = kind(value)
    except ValueError:
        raise ValueError(f"{column} is not a number: {value!r}") from None
    if not low <= number <= high:
        raise ValueError(f"{column} must be between {low} and {high}: {value!r}")
    return number


def _record(row: dict) -> CanonicalProduct:
    missing = [column for column in COLUMNS if column not in row]
    if missing:
        raise ValueError(f"missing columns: {', '.join(missing)}")
    if None in row or None in row.values():
        raise ValueError("wrong number of columns")
    supplier, item_number = _text(row, "supplier"), _text(row, "item_number")
    price = _number(row, "price", float, 0.01, 1_000_000)
    currency = _text(row, "currency").upper()
    needs_review = _text(row, "needs_review").lower()
    if needs_review not in ("true", "false"):
        raise ValueError(f"needs_review must be true or false: {needs_review!r}")
    return CanonicalProduct(
        product_id=f"{supplier}#{item_number}",
        name=_text(row, "name"),
        brand=row["brand"].strip() or None,
        supplier=supplier,
        source=_text(row, "source"),
        unit_cost_gbp=fx.to_gbp(price, currency),
        currency_original=currency,
        unit_cost_original=price,
        weight_kg=round(_number(row, "weight_kg", float, 0.001, 10_000), 3),
        moq=_number(row, "order_size", int, 1, 1_000_000),
        original_file=_text(row, "original_file"),
        original_row=_number(row, "original_row", int, 1, 1_000_000_000),
        needs_review=needs_review == "true",
        ingested_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


def parse(source: str, text: str):
    """Parse one file in the shared format; source labels its rejects."""
    records, rejects = {}, []
    reader = csv.DictReader(io.StringIO(text, newline=""))
    while True:
        row = {}
        try:
            row = next(reader)
            record = _record(row)
            first = records.setdefault(record.product_id, record)
            if first is not record:
                raise ValueError(
                    f"repeats the item in row {first.original_row} of {first.original_file}")
        except StopIteration:
            return list(records.values()), rejects
        except (ValueError, csv.Error) as exc:
            rejects.append(Reject(source, str(exc), row))
