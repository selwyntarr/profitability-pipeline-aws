"""Mock supplier API: paginated product feed behind an API key.

GET /products?page=1&page_size=50  (header X-API-Key required)
Page 2 returns 503 the first time each X-Run-Id asks for it, as a staged failure.
Serves the feed built by seed/prepare_data.py (Abt-Buy products
with made-up costs) under the supplier's own field names.
"""

import json
import os

from fastapi import FastAPI, Header, HTTPException, Query

app = FastAPI(title="mock-supplier-api")

FEED_PATH = os.environ.get("API_FEED", "/feeds/api_feed.json")
API_KEY = os.environ.get("SUPPLIER_API_KEY", "demo-supplier-key")
FIELDS = {
    "sku": "item_number", "title": "name", "manufacturer": "brand", "unit_price": "price",
    "currency": "currency", "weight_kg": "weight_kg", "min_order_qty": "order_size",
}
failed_runs: set[str] = set()


def _load_products() -> list[dict]:
    try:
        with open(FEED_PATH) as f:
            return json.load(f)
    except FileNotFoundError:
        raise HTTPException(
            status_code=503, detail=f"feed not found: {FEED_PATH}; run make seed") from None


@app.get("/health")
def health():
    return {"ok": True, "products": len(_load_products())}


@app.get("/products")
def products(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    x_api_key: str | None = Header(None),
    x_run_id: str | None = Header(None),
):
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="invalid api key")
    if page == 2 and x_run_id and x_run_id not in failed_runs:
        failed_runs.add(x_run_id)
        raise HTTPException(status_code=503, detail="staged temporary failure")
    feed = _load_products()
    start = (page - 1) * page_size
    items = [{theirs: product[ours] for theirs, ours in FIELDS.items()}
             for product in feed[start : start + page_size]]
    return {
        "page": page,
        "page_size": page_size,
        "total": len(feed),
        "has_more": start + page_size < len(feed),
        "items": items,
    }
