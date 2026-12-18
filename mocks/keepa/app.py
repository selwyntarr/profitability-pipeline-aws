"""Mock Keepa API: UK market snapshots by product identifier.

GET /product?ident=<ident>  ->  price, 90d avg, sales rank, units_sold_30d, offers
Unknown identifiers (deterministic ~20%) return 404, like a product Keepa
has never tracked. make seed writes the price of every priced shop product to
data/feeds/keepa_seed.json, so those are always known.
"""

import json
import os
import sys

from fastapi import FastAPI, HTTPException

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import marketsim  # noqa: E402

app = FastAPI(title="mock-keepa")

SEED_PATH = os.environ.get("KEEPA_SEED", "/feeds/keepa_seed.json")


def _load_seed() -> dict[str, dict]:
    try:
        with open(SEED_PATH) as f:
            return json.load(f)
    except FileNotFoundError:
        raise HTTPException(
            status_code=503, detail=f"seed not found: {SEED_PATH}; run make seed") from None


@app.get("/health")
def health():
    return {"ok": True, "seeded_entries": len(_load_seed())}


@app.get("/product")
def product(ident: str):
    override = _load_seed().get(ident)
    if override is None and not marketsim.has_market_data(ident):
        raise HTTPException(status_code=404, detail="product not tracked")
    return marketsim.market(ident, override)
