"""Reads a dropped semicolon CSV with decimal commas and lands it in S3.

A file that isn't in that format is refused whole, because 1.234 could then mean
two different prices.
"""

import csv
import io
import os
import re
import sys

sys.path.insert(0, SOURCES := os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(SOURCES), "shared"))
from landing import land
from make_drop import COLUMNS, DROP

DECIMAL_COMMA = re.compile(r"([1-9]\d{0,2}(\.\d{3})+|\d+)(,\d+)?")


def to_decimal_point(text: str) -> str:
    """Turn 1.234,50 into 1234.50, and leave text that isn't a number for ingest to reject."""
    text = text.strip()
    if DECIMAL_COMMA.fullmatch(text):
        return text.replace(".", "").replace(",", ".")
    try:
        float(text)
    except ValueError:
        return text
    raise ValueError(f"{text!r} is not written like 1.234,50")


def read(content: bytes, file: str) -> list[dict]:
    reader = csv.DictReader(
        io.StringIO(content.decode("utf-8-sig"), newline=""), delimiter=";", strict=True)
    if reader.fieldnames != COLUMNS:
        raise ValueError(f"expected the columns {';'.join(COLUMNS)}")
    rows = []
    for position, row in enumerate(reader, 1):
        if None in row or None in row.values():
            raise ValueError(f"row {position} has the wrong number of columns")
        try:
            numbers = {c: to_decimal_point(row[c]) for c in ("price", "weight_kg", "order_size")}
        except ValueError as exc:
            raise ValueError(f"row {position}: {exc}") from None
        rows.append({
            **row, **numbers, "supplier": "Lindenhof-Handel", "source": "file_drop",
            "original_file": file, "original_row": position, "needs_review": "false",
        })
    if not rows:
        raise ValueError("the file has no products")
    return rows


def main(path: str = DROP) -> None:
    file = os.path.basename(path)
    try:
        with open(path, "rb") as f:
            content = f.read()
        rows = read(content, file)
    except (OSError, ValueError, csv.Error) as exc:
        sys.exit(f"ERROR: could not read the dropped file {path}: {exc}\nNothing was uploaded.")
    print(f"read {len(rows)} rows -> {land('file_drop', {file: content}, rows)}")


if __name__ == "__main__":
    main(*sys.argv[1:])
