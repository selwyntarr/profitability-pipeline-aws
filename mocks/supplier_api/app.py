"""Mock Chinese supplier API: paginated product feed behind an API key.

GET /products?page=1&page_size=50  (header X-API-Key required)
Serves the feed built by seed/prepare_data.py (real Open Food Facts EANs
with synthesized FOB costs).
"""

import json
import os

from fastapi import FastAPI, Header, HTTPException, Query

app = FastAPI(title="mock-supplier-api")

FEED_PATH = os.environ.get("API_FEED", "/feeds/api_feed.json")
API_KEY = os.environ.get("SUPPLIER_API_KEY", "demo-supplier-key")

_products: list[dict] = []
if os.path.exists(FEED_PATH):
    with open(FEED_PATH) as f:
        _products = json.load(f)


@app.get("/health")
def health():
    return {"ok": True, "products": len(_products)}


@app.get("/products")
def products(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    x_api_key: str | None = Header(None),
):
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="invalid api key")
    start = (page - 1) * page_size
    items = _products[start : start + page_size]
    return {
        "page": page,
        "page_size": page_size,
        "total": len(_products),
        "has_more": start + page_size < len(_products),
        "items": items,
    }
