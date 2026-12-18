"""Build the project's supplier offers, shop catalogue and source feeds.

Downloads the Abt-Buy benchmark into data/raw/ once, then writes the same
files on every run. The README's "Data" section describes each output.
"""

import csv
import hashlib
import http.client
import io
import json
import os
import sys
import urllib.request
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "shared"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mocks"))
import marketsim
from pipeline_shared import fx
from pipeline_shared.normalize import COLUMNS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("CONFIG_DIR", os.path.join(ROOT, "config"))
DATA_DIR = os.path.join(ROOT, "data")
DATASET_URL = "https://dbs.uni-leipzig.de/files/datasets/Abt-Buy.zip"
DATASET_SHA256 = "b9ff2937d97371b7a00b0a97033213bfbdee24e8f1a0718a41ea8364472a8ff8"

SEED = "abt-buy-v1"
SUPPLIERS = {
    "scrape": ("Northgate-Web", "NGW", "GBP", "website.csv"),
    "email": ("Harbour-Trading", "HBT", "GBP", "pricelist_001.csv"),
    "email_pdf": ("Castle-Supplies", "CTS", "GBP", "pricelist.pdf"),
    "email_scan": ("Oldbridge-Stores", "OBS", "GBP", "pricelist_scan.pdf"),
    "api": ("Bluewave-Global", "BWG", "USD", "api_feed.json"),
    "file_drop": ("Lindenhof-Handel", "LDH", "EUR", "offers.csv"),
}
SHOWCASE_ID = "18960"
SHARED_PRODUCTS = 30
PRACTICE_SHARE = 0.6
SHOP_COLUMNS = ["shop_id", "name", "brand", "description", "price", "currency"]
ANSWER_COLUMNS = ["supplier", "item_number", "product_id", "shop_id"]


def _valid(content: bytes) -> bool:
    return hashlib.sha256(content).hexdigest() == DATASET_SHA256


def load_dataset() -> list[list[dict]]:
    path = os.path.join(DATA_DIR, "raw", "Abt-Buy.zip")
    content = b""
    if os.path.exists(path):
        with open(path, "rb") as f:
            content = f.read()
    if not _valid(content):
        print(f"downloading {DATASET_URL}")
        with urllib.request.urlopen(DATASET_URL, timeout=30) as resp:
            content = resp.read()
        if not _valid(content):
            raise ValueError("the downloaded file is not the expected dataset")
        _write(path, content)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return [
            list(csv.DictReader(io.StringIO(archive.read(name).decode("latin-1"), newline="")))
            for name in ("Abt.csv", "Buy.csv", "abt_buy_perfectMapping.csv")
        ]


def _write(path: str, content: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    partial = f"{path}.partial"
    try:
        with open(partial, "wb") as f:
            f.write(content)
        os.replace(partial, path)
    finally:
        if os.path.exists(partial):
            os.remove(partial)


def _csv(columns: list[str], rows: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _usd(price: str) -> str:
    return price.replace("$", "").replace(",", "").strip()


def group_products(abt: list[dict], buy: list[dict], mapping: list[dict]) -> dict:
    """Map every product to the group of products it is linked to by a match."""
    groups = {("abt", r["id"]): {("abt", r["id"])} for r in abt}
    groups |= {("buy", r["id"]): {("buy", r["id"])} for r in buy}
    for pair in mapping:
        merged = groups["abt", pair["idAbt"]] | groups["buy", pair["idBuy"]]
        for member in merged:
            groups[member] = merged
    return {member: min(group) for member, group in groups.items()}


def choose_sellers(abt: list[dict]) -> dict[str, list[str]]:
    """Give each product one supplier, and the shared ones two to six."""
    rng = marketsim._rng(f"{SEED}:sellers")
    ids = [r["id"] for r in abt]
    rng.shuffle(ids)
    ids.sort(key=lambda abt_id: abt_id != SHOWCASE_ID)
    sources = list(SUPPLIERS)
    sellers = {}
    for i, abt_id in enumerate(ids):
        if i < SHARED_PRODUCTS:
            sellers[abt_id] = rng.sample(sources, 6 - i % 5)
        else:
            sellers[abt_id] = [sources[i % len(sources)]]
    return sellers


def build(abt: list[dict], buy: list[dict], mapping: list[dict]) -> dict[str, bytes]:
    """Return the content of every output file, keyed by path under data/."""
    group_of = group_products(abt, buy, mapping)
    order = sorted(set(group_of.values()))
    marketsim._rng(f"{SEED}:split").shuffle(order)
    order.sort(key=lambda group: group != ("abt", SHOWCASE_ID))
    practice = set(order[: round(len(order) * PRACTICE_SHARE)])
    hidden = set(order[4::5])

    matches: dict[str, list[str]] = {}
    for pair in mapping:
        matches.setdefault(pair["idAbt"], []).append(pair["idBuy"])
    shop_price = {r["id"]: _usd(r["price"]) for r in buy}
    brands = {r["manufacturer"].split()[0].lower() for r in buy if r["manufacturer"].strip()}

    shop = {"practice": [], "final_test": []}
    for r in buy:
        group = group_of["buy", r["id"]]
        if group not in hidden:
            shop["practice" if group in practice else "final_test"].append({
                "shop_id": r["id"], "name": r["name"], "brand": r["manufacturer"],
                "description": r["description"], "price": shop_price[r["id"]],
                "currency": "USD" if shop_price[r["id"]] else "",
            })

    offers = {source: [] for source in SUPPLIERS}
    parts = {"practice": ([], []), "final_test": ([], [])}
    keepa = {}
    sellers = choose_sellers(abt)
    for r in abt:
        abt_id, group = r["id"], group_of["abt", r["id"]]
        rng = marketsim._rng(f"{SEED}:{abt_id}:product")
        matched = matches.get(abt_id, [])
        known = [_usd(r["price"]), *(shop_price[m] for m in matched)]
        retail_usd = next((float(p) for p in known if p), rng.uniform(20, 300))
        retail_gbp = fx.to_gbp(retail_usd, "USD")
        market_gbp = round(retail_gbp * rng.uniform(0.9, 1.1), 2)
        cost_gbp = marketsim.supplier_cost_gbp(f"{SEED}:{abt_id}", retail_gbp)
        first_word = r["name"].split()[0]
        part_offers, part_answers = parts["practice" if group in practice else "final_test"]
        for i, source in enumerate(sellers[abt_id]):
            supplier, prefix, currency, original_file = SUPPLIERS[source]
            row = len(offers[source]) + 1
            item_number = f"{prefix}-{row:04d}"
            offer = {
                "supplier": supplier,
                "source": source,
                "item_number": item_number,
                "name": r["name"],
                "brand": first_word if first_word.lower() in brands else "",
                "price": f"{cost_gbp * (1 + i * 0.05) / fx.to_gbp(1, currency):.2f}",
                "currency": currency,
                "weight_kg": marketsim.weight_kg_for(f"{SEED}:{abt_id}"),
                "order_size": marketsim._rng(f"{SEED}:{item_number}").choice([10, 20, 50, 100]),
                "original_file": original_file,
                "original_row": row,
                "needs_review": "false",
            }
            offers[source].append(offer)
            part_offers.append(offer)
            visible = [] if group in hidden else matched
            part_answers.extend({
                "supplier": supplier, "item_number": item_number,
                "product_id": abt_id, "shop_id": shop_id,
            } for shop_id in visible or [""])
            if marketsim.has_market_data(item_number):
                keepa[item_number] = {"price_gbp": market_gbp}

    files = {f"offers/{source}.csv": _csv(COLUMNS, rows) for source, rows in offers.items()}
    files["shop_catalogue.csv"] = _csv(
        SHOP_COLUMNS, sorted(shop["practice"] + shop["final_test"], key=lambda r: int(r["shop_id"])))
    for part, (part_offers, part_answers) in parts.items():
        files[f"{part}/offers.csv"] = _csv(COLUMNS, part_offers)
        files[f"{part}/shop_catalogue.csv"] = _csv(SHOP_COLUMNS, shop[part])
        files[f"{part}/answers.csv"] = _csv(ANSWER_COLUMNS, part_answers)
    files["feeds/api_feed.json"] = json.dumps(offers["api"]).encode()
    files["feeds/email/pricelist_001.csv"] = files["offers/email.csv"]
    files["feeds/keepa_seed.json"] = json.dumps(keepa).encode()
    return files


def main() -> None:
    try:
        files = build(*load_dataset())
    except (OSError, http.client.HTTPException, ValueError) as exc:
        sys.exit(f"ERROR: could not prepare the Abt-Buy dataset: {exc}\n"
                 f"Nothing was written. Connect to the internet and run `make seed` again.")
    email_dir = os.path.join(DATA_DIR, "feeds", "email")
    if os.path.isdir(email_dir):
        for old in os.listdir(email_dir):
            os.remove(os.path.join(email_dir, old))
    for name, content in files.items():
        _write(os.path.join(DATA_DIR, name), content)
    print(f"wrote {len(files)} files -> {DATA_DIR}")


if __name__ == "__main__":
    main()
