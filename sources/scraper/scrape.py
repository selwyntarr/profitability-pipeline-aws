"""Real web scraper: crawls books.toscrape.com (a site explicitly built for
scraping practice) as the 'web supplier' source, and lands CSVs in S3.

Polite by design: sequential requests with a small delay, custom UA.
Books have no weight; a deterministic synthetic weight is assigned per UPC
so the cost model has something to work with (stated in the README).
"""

import argparse
import csv
import io
import os
import re
import sys
import time
from datetime import datetime, timezone

import boto3
import requests
from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "mocks"))
import marketsim  # noqa: E402

BASE = "https://books.toscrape.com/"
BUCKET = os.environ.get("RAW_BUCKET", "raw-supplier-data")
ENDPOINT = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")
DELAY_S = 0.15
COLUMNS = ["sku", "upc", "title", "price_gbp", "availability", "category", "weight_kg", "moq"]

session = requests.Session()
session.headers["User-Agent"] = "profit-pipeline-demo/1.0 (portfolio project)"

PRICE_RE = re.compile(r"([\d.]+)")
STOCK_RE = re.compile(r"(\d+)")


def get_soup(url: str) -> BeautifulSoup:
    resp = session.get(url, timeout=30)
    resp.raise_for_status()
    time.sleep(DELAY_S)
    return BeautifulSoup(resp.text, "html.parser")


def scrape_detail(url: str) -> dict:
    soup = get_soup(url)
    table = {
        row.th.get_text(strip=True): row.td.get_text(strip=True)
        for row in soup.select("table.table tr")
    }
    title = soup.select_one("div.product_main h1").get_text(strip=True)
    price = float(PRICE_RE.search(table.get("Price (excl. tax)", "0")).group(1))
    stock_m = STOCK_RE.search(table.get("Availability", ""))
    crumbs = soup.select("ul.breadcrumb li a")
    upc = table.get("UPC", "")
    return {
        "sku": upc,
        "upc": upc,
        "title": title,
        "price_gbp": price,
        "availability": int(stock_m.group(1)) if stock_m else 0,
        "category": crumbs[-1].get_text(strip=True) if len(crumbs) >= 3 else "",
        "weight_kg": marketsim.weight_kg_for(upc),
        "moq": 20,
    }


def scrape(max_pages: int) -> list[dict]:
    rows, page_url, page_no = [], BASE + "catalogue/page-1.html", 0
    while page_url and page_no < max_pages:
        soup = get_soup(page_url)
        page_no += 1
        for art in soup.select("article.product_pod h3 a"):
            detail_url = BASE + "catalogue/" + art["href"].replace("../", "")
            try:
                rows.append(scrape_detail(detail_url))
            except Exception as exc:
                print(f"WARN: failed {detail_url}: {exc}")
        nxt = soup.select_one("li.next a")
        page_url = BASE + "catalogue/" + nxt["href"] if nxt else None
        print(f"page {page_no}: {len(rows)} products so far")
    return rows


def upload(rows: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    now = datetime.now(timezone.utc)
    key = f"scrape/{now:%Y-%m-%d}/books_{now:%H%M%S}.csv"
    s3 = boto3.client("s3", endpoint_url=ENDPOINT)
    s3.put_object(Bucket=BUCKET, Key=key, Body=buf.getvalue().encode("utf-8"))
    return key


def main() -> None:
    ap = argparse.ArgumentParser()
    default_pages = 10 if os.environ.get("SCALE", "demo") == "demo" else 50
    ap.add_argument("--max-pages", type=int, default=default_pages)
    args = ap.parse_args()
    rows = scrape(args.max_pages)
    key = upload(rows)
    print(f"scraped {len(rows)} products -> s3://{BUCKET}/{key}")


if __name__ == "__main__":
    main()
