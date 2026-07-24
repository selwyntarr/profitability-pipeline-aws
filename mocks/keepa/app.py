"""Mock Keepa API: UK market snapshots by EAN/ASIN/UPC.

GET /product?ean=<ident>  ->  price, 90d avg, sales rank, units_sold_30d, offers
Unknown identifiers (deterministic ~20%) return 404, like a product Keepa
has never tracked. Real market entries can be provided via a seed file
(data/feeds/keepa_seed.json) mounted into the container.
"""

import json
import os
import sys

from fastapi import FastAPI, HTTPException

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import marketsim  # noqa: E402

app = FastAPI(title="mock-keepa")

SEED_PATH = os.environ.get("KEEPA_SEED", "/feeds/keepa_seed.json")
_seed: dict[str, dict] = {}
if os.path.exists(SEED_PATH):
    with open(SEED_PATH) as f:
        _seed = json.load(f)


@app.get("/health")
def health():
    return {"ok": True, "seeded_entries": len(_seed)}


@app.get("/product")
def product(ean: str):
    override = _seed.get(ean)
    if override is None and not marketsim.has_market_data(ean):
        raise HTTPException(status_code=404, detail="product not tracked")
    return marketsim.market(ean, override)
