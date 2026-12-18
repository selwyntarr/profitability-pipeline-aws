"""Web scraper: crawls the supplier website page by page and lands its products in S3.

Polite by design: sequential requests with a small delay and a custom user agent.
"""

import os
import sys
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, SOURCES := os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(SOURCES), "shared"))
from landing import land

SITE_URL = os.environ.get("SUPPLIER_SITE_URL", "http://localhost:8103/")
DELAY_S = 0.15
CELLS = {"item-number", "name", "brand", "price", "weight", "order-size"}

session = requests.Session()
session.headers["User-Agent"] = "profit-pipeline-demo/1.0 (portfolio project)"


def read_products(soup: BeautifulSoup, file: str) -> list[dict]:
    rows = []
    for position, tr in enumerate(soup.select("table.products tbody tr"), 1):
        cell = {td["class"][0]: td.get_text(strip=True) for td in tr.select("td[class]")}
        if missing := CELLS - cell.keys():
            raise ValueError(f"{file} row {position} has no {', '.join(sorted(missing))}")
        rows.append({
            "supplier": "Northgate-Web",
            "source": "scrape",
            "item_number": cell["item-number"],
            "name": cell["name"],
            "brand": cell["brand"],
            "price": cell["price"].removeprefix("£").replace(",", ""),
            "currency": "GBP",
            "weight_kg": cell["weight"].removesuffix(" kg"),
            "order_size": cell["order-size"],
            "original_file": file,
            "original_row": position,
            "needs_review": "false",
        })
    return rows


def scrape() -> tuple[dict[str, bytes], list[dict]]:
    url, pages, rows = SITE_URL, {}, []
    while url:
        resp = session.get(url, timeout=30)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.content, "html.parser")
        file = f"page_{len(pages) + 1:04d}.html"
        products = read_products(soup, file)
        if not products:
            raise ValueError(f"no products found on {url}")
        pages[file] = resp.content
        rows += products
        print(f"page {len(pages)}: {len(rows)} products so far")
        link = soup.select_one("a[rel=next]")
        url = urljoin(url, link["href"]) if link else None
        time.sleep(DELAY_S)
    return pages, rows


def main() -> None:
    try:
        pages, rows = scrape()
    except (requests.RequestException, ValueError) as exc:
        sys.exit(f"ERROR: could not read the supplier website: {exc}\nNothing was uploaded.")
    print(f"scraped {len(rows)} products -> {land('scrape', pages, rows)}")


if __name__ == "__main__":
    main()
