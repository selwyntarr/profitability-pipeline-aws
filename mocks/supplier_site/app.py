"""Mock supplier website: an HTML product list, 20 to a page.

GET /?page=1
Serves data/offers/scrape.csv, then one made-up product that has no price.
"""

import csv
import os
from html import escape

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse

app = FastAPI(title="mock-supplier-site")

OFFERS_PATH = os.environ.get("SITE_OFFERS", "/offers/scrape.csv")
PAGE_SIZE = 20
NO_PRICE = {
    "item_number": "NGW-9999", "name": "Made-up product with no price", "brand": "",
    "price": "", "weight_kg": "0.5", "order_size": "10",
}


def _load_products() -> list[dict]:
    try:
        with open(OFFERS_PATH, newline="", encoding="utf-8") as f:
            return [*csv.DictReader(f), NO_PRICE]
    except FileNotFoundError:
        raise HTTPException(
            status_code=503, detail=f"offers not found: {OFFERS_PATH}; run make seed") from None


def _row(product: dict) -> str:
    price = f"£{float(product['price']):,.2f}" if product["price"] else ""
    cells = {
        "item-number": product["item_number"], "name": product["name"],
        "brand": product["brand"], "price": price,
        "weight": f"{product['weight_kg']} kg", "order-size": product["order_size"],
    }
    return "<tr>" + "".join(
        f'<td class="{name}">{escape(value)}</td>' for name, value in cells.items()) + "</tr>"


@app.get("/health")
def health():
    return {"ok": True, "products": len(_load_products())}


@app.get("/", response_class=HTMLResponse)
def products(page: int = Query(1, ge=1)):
    listed = _load_products()
    last = -(-len(listed) // PAGE_SIZE)
    if page > last:
        raise HTTPException(status_code=404, detail="no such page")
    rows = "\n".join(map(_row, listed[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]))
    previous_link = f'<a rel="prev" href="/?page={page - 1}">Previous</a>' if page > 1 else ""
    next_link = f'<a rel="next" href="/?page={page + 1}">Next</a>' if page < last else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Northgate-Web trade prices</title></head>
<body>
<h1>Northgate-Web trade prices</h1>
<table class="products">
<thead><tr><th>Item</th><th>Product</th><th>Brand</th><th>Unit price</th><th>Weight</th><th>Minimum order</th></tr></thead>
<tbody>
{rows}
</tbody>
</table>
<nav>{previous_link} Page {page} of {last} {next_link}</nav>
</body>
</html>"""
