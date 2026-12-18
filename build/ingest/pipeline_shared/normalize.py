"""Per-source CSV parsers → canonical product records.

Each source lands CSVs with a different schema and different dirtiness;
the parser is chosen from the S3 key prefix (api/, email/, scrape/).
Every parser returns (records, rejects) and never raises on a bad row.
"""

import csv
import io
from datetime import datetime, timezone

from . import fx
from .models import CanonicalProduct, Reject

SUPPLIERS = {"api": "GZ-Foods", "email": "SZH-Trading", "scrape": "Books-Wholesale-UK"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ean_ok(ean: str) -> bool:
    return ean.isdigit() and 8 <= len(ean) <= 13


def _record(source, sku, name, ean, cost, currency, weight_kg, moq):
    supplier = SUPPLIERS[source]
    ident = ean if ean else sku
    return CanonicalProduct(
        product_id=f"{supplier}#{ident}",
        name=name,
        ean=ean or None,
        supplier=supplier,
        source=source,
        unit_cost_gbp=fx.to_gbp(cost, currency),
        currency_original=currency,
        unit_cost_original=cost,
        weight_kg=round(weight_kg, 3),
        moq=moq,
        ingested_at=_now(),
    )


def parse_api(text: str):
    """api/ CSVs: sku,ean,name,brand,unit_cost_usd,weight_g,moq,category"""
    records, rejects = [], []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            name = (row.get("name") or "").strip()
            if len(name) < 3:
                raise ValueError("missing name")
            cost = float(row["unit_cost_usd"])
            if cost <= 0:
                raise ValueError("non-positive cost")
            ean = (row.get("ean") or "").strip()
            ean = ean if _ean_ok(ean) else ""
            weight_g = row.get("weight_g") or ""
            weight = float(weight_g) / 1000 if weight_g else 0.5  # default 500 g
            records.append(_record(
                "api", row["sku"].strip(), name, ean, cost, "USD",
                weight, int(row.get("moq") or 100),
            ))
        except (KeyError, ValueError, TypeError) as exc:
            rejects.append(Reject("api", str(exc) or "unparseable row", dict(row)))
    return records, rejects


def parse_email(text: str):
    """email/ CSVs: 'Item No.','Description','EAN Code','FOB Price USD','Weight (KG)','MOQ'"""
    records, rejects = [], []
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return records, rejects
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    for row in reader:
        try:
            if None in row or any(k is None for k in row):
                raise ValueError("malformed row (column mismatch)")
            name = (row.get("Description") or "").strip()
            if len(name) < 3:
                raise ValueError("missing description")
            price_raw = (row.get("FOB Price USD") or "").strip()
            if not price_raw:
                raise ValueError("missing FOB price")
            cost = float(price_raw)
            if cost <= 0:
                raise ValueError("non-positive cost")
            ean = (row.get("EAN Code") or "").strip()
            if ean and not _ean_ok(ean):
                raise ValueError(f"invalid EAN: {ean}")
            weight_raw = (row.get("Weight (KG)") or "").strip()
            weight = float(weight_raw) if weight_raw else 0.5
            records.append(_record(
                "email", (row.get("Item No.") or "").strip(), name, ean,
                cost, "USD", weight, int(row.get("MOQ") or 100),
            ))
        except (KeyError, ValueError, TypeError) as exc:
            rejects.append(Reject("email", str(exc) or "unparseable row", dict(row)))
    return records, rejects


def parse_scrape(text: str):
    """scrape/ CSVs: sku,upc,title,price_gbp,availability,category,weight_kg"""
    records, rejects = [], []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            name = (row.get("title") or "").strip()
            if len(name) < 3:
                raise ValueError("missing title")
            cost = float(row["price_gbp"])
            if cost <= 0:
                raise ValueError("non-positive cost")
            upc = (row.get("upc") or "").strip()
            records.append(_record(
                "scrape", row.get("sku") or upc, name,
                upc if _ean_ok(upc) else "", cost, "GBP",
                float(row.get("weight_kg") or 0.3), int(row.get("moq") or 20),
            ))
        except (KeyError, ValueError, TypeError) as exc:
            rejects.append(Reject("scrape", str(exc) or "unparseable row", dict(row)))
    return records, rejects


PARSERS = {"api": parse_api, "email": parse_email, "scrape": parse_scrape}


def parse(source: str, text: str):
    if source not in PARSERS:
        raise ValueError(f"no parser for source {source!r}")
    return PARSERS[source](text)
