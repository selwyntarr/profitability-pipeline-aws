"""Deterministic UK-market simulator shared by the Keepa and Seller API mocks.

Every value is derived from a SHA-256 of the product identifier, so results
are stable across runs and containers without any shared state. Real market
entries (e.g. from an Amazon UK dataset) can override the synthesis via a
seed file; identifiers without an override get plausible synthetic data.
"""

import hashlib
import math
import random

COVERAGE = 0.80        # share of identifiers Keepa "knows" (rest -> 404)
RESTRICTED_RATE = 0.07 # share of listings gated by Amazon


def _rng(key: str) -> random.Random:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return random.Random(int(digest[:12], 16))


def has_market_data(ident: str) -> bool:
    return _rng(f"{ident}:coverage").random() < COVERAGE


def market(ident: str, override: dict | None = None) -> dict:
    """Keepa-shaped market snapshot for an identifier."""
    if override:
        base = dict(override)
    else:
        r = _rng(f"{ident}:market")
        # log-uniform price between ~£4 and ~£60
        price = round(math.exp(r.uniform(math.log(4.0), math.log(60.0))), 2)
        base = {
            "price_gbp": price,
            "sales_rank": int(math.exp(r.uniform(math.log(500), math.log(400_000)))),
        }
    r2 = _rng(f"{ident}:market2")
    price = base["price_gbp"]
    rank = base.get("sales_rank") or int(
        math.exp(r2.uniform(math.log(500), math.log(400_000)))
    )
    avg90 = round(price * r2.uniform(0.78, 1.15), 2)
    # sold units correlate inversely with rank, with noise; missing for ~30%
    sold_base = 45_000.0 * rank ** -0.55
    units_sold_30d = (
        int(sold_base * r2.uniform(0.6, 1.6)) if r2.random() < 0.7 else None
    )
    return {
        "ident": ident,
        "price_gbp": price,
        "avg_price_90d_gbp": avg90,
        "sales_rank": rank,
        "units_sold_30d": units_sold_30d,
        "offer_count": r2.randint(1, 14),
    }


def fees_estimate(ident: str, price_gbp: float) -> dict:
    """Seller-API-shaped fee estimate: referral + FBA with per-product weight and noise."""
    r = _rng(f"{ident}:fees")
    weight_kg = weight_kg_for(ident)
    referral = round(price_gbp * r.uniform(0.143, 0.153), 2)
    bands = [(0.15, 1.83), (0.25, 2.29), (0.50, 2.94), (1.00, 3.48), (2.00, 4.66)]
    fba = 6.50
    for max_kg, fee in bands:
        if weight_kg <= max_kg:
            fba = fee
            break
    fba = round(fba * r.uniform(0.97, 1.06), 2)
    return {
        "ident": ident,
        "referral_fee_gbp": referral,
        "fba_fee_gbp": fba,
        "total_fees_gbp": round(referral + fba, 2),
    }


def is_restricted(ident: str) -> bool:
    return _rng(f"{ident}:gating").random() < RESTRICTED_RATE


def supplier_cost_gbp(ident: str, price_gbp: float) -> float:
    """Synthesized FOB cost: a seeded fraction of UK retail (open datasets
    carry retail prices, not supplier costs — documented in docs/reference.md)."""
    r = _rng(f"{ident}:cost")
    return round(price_gbp * r.uniform(0.18, 0.45), 2)


def weight_kg_for(ident: str) -> float:
    r = _rng(f"{ident}:weight")
    return round(math.exp(r.uniform(math.log(0.05), math.log(2.0))), 3)
