"""Prepare real product data and build the three source feeds.

Downloads a slice of the Open Food Facts dump (real EAN-barcoded products)
by streaming the gzipped TSV and stopping once enough valid rows are
collected — the full dump is ~9 GB and is never fully downloaded. If the
network is unavailable, falls back to the committed sample in data/sample/.

Outputs (data/feeds/):
  api_feed.json     — supplier API products (real EANs, synthesized FOB costs)
  email/*.csv       — messy price-list CSVs for the email source
  keepa_seed.json   — real market overrides for the Keepa mock (empty when
                      no Amazon UK dataset is configured; the mock then
                      synthesizes deterministically)

Supplier costs are synthesized as a seeded fraction of simulated UK retail
(open datasets carry retail prices, not FOB costs) — stated in the README.
"""

import argparse
import csv
import gzip
import io
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mocks"))
import marketsim  # noqa: E402

OFF_URL = "https://static.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz"
RAW_DIR = os.path.join(ROOT, "data", "raw")
FEEDS_DIR = os.path.join(ROOT, "data", "feeds")
SAMPLE = os.path.join(ROOT, "data", "sample", "off_sample.csv")

SCALES = {
    "demo": {"api": 400, "email": 300, "email_chunk": 150},
    "large": {"api": 60_000, "email": 40_000, "email_chunk": 5_000},
}

FIELDS = ["code", "product_name", "brands", "quantity", "categories_en"]


def stream_off_rows(needed: int):
    """Stream the OFF dump, yielding valid rows until `needed` collected."""
    req = urllib.request.Request(OFF_URL, headers={"User-Agent": "profit-pipeline-demo/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        gz = gzip.GzipFile(fileobj=resp)
        text = io.TextIOWrapper(gz, encoding="utf-8", errors="replace")
        reader = csv.DictReader(text, delimiter="\t")
        got = 0
        for row in reader:
            code = (row.get("code") or "").strip()
            name = (row.get("product_name") or "").strip()
            if not (code.isdigit() and 8 <= len(code) <= 13 and len(name) >= 3):
                continue
            yield {f: (row.get(f) or "").strip() for f in FIELDS}
            got += 1
            if got >= needed:
                return


def load_or_download(scale: str, needed: int) -> list[dict]:
    os.makedirs(RAW_DIR, exist_ok=True)
    cache = os.path.join(RAW_DIR, f"off_{scale}.csv")
    if os.path.exists(cache):
        with open(cache, newline="") as f:
            rows = list(csv.DictReader(f))
        if len(rows) >= needed:
            print(f"using cached {cache} ({len(rows)} rows)")
            return rows[:needed]
    try:
        print(f"streaming {needed} rows from Open Food Facts …")
        rows = list(stream_off_rows(needed))
        if len(rows) < min(needed, 100):
            raise RuntimeError(f"only {len(rows)} rows streamed")
        with open(cache, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(rows)
        print(f"cached {len(rows)} rows -> {cache}")
        return rows
    except Exception as exc:  # network-less fallback
        print(f"WARN: download failed ({exc}); falling back to committed sample")
        with open(SAMPLE, newline="") as f:
            rows = list(csv.DictReader(f))
        # tile the sample deterministically up to `needed`
        out = []
        i = 0
        while len(out) < needed:
            r = dict(rows[i % len(rows)])
            if i >= len(rows):  # derive a distinct synthetic EAN for repeats
                r["code"] = f"{int(r['code']) + i:013d}"[:13]
            out.append(r)
            i += 1
        return out


WEIGHT_RE = re.compile(r"([\d.,]+)\s*(kg|g|l|ml|cl)\b", re.I)


def weight_kg(row: dict, ean: str) -> float:
    m = WEIGHT_RE.search(row.get("quantity") or "")
    if m:
        try:
            val = float(m.group(1).replace(",", "."))
            unit = m.group(2).lower()
            factor = {"kg": 1.0, "g": 0.001, "l": 1.0, "ml": 0.001, "cl": 0.01}[unit]
            w = val * factor
            if 0.005 <= w <= 25:
                return round(w, 3)
        except ValueError:
            pass
    return marketsim.weight_kg_for(ean)


def build_api_feed(rows: list[dict]) -> list[dict]:
    feed = []
    for i, row in enumerate(rows):
        ean = row["code"]
        price = marketsim.market(ean)["price_gbp"]
        cost_gbp = marketsim.supplier_cost_gbp(ean, price)
        r = marketsim._rng(f"{ean}:apiquirks")
        item = {
            "sku": f"GZF-{i:06d}",
            "ean": ean if r.random() > 0.04 else None,  # occasional nulls
            "name": row["product_name"],
            "brand": row["brands"] or None,
            "unit_cost_usd": round(cost_gbp / 0.79, 2),
            "weight_g": int(weight_kg(row, ean) * 1000) if r.random() > 0.06 else None,
            "moq": r.choice([50, 100, 200, 500]),
            "category": (row.get("categories_en") or "").split(",")[0] or None,
        }
        feed.append(item)
    return feed


def build_email_chunks(rows: list[dict], chunk_size: int) -> int:
    email_dir = os.path.join(FEEDS_DIR, "email")
    os.makedirs(email_dir, exist_ok=True)
    for old in os.listdir(email_dir):
        os.remove(os.path.join(email_dir, old))
    headers = ["Item No.", "Description", "EAN Code", "FOB Price USD", "Weight (KG)", "MOQ"]
    n_chunks = 0
    for start in range(0, len(rows), chunk_size):
        chunk = rows[start : start + chunk_size]
        path = os.path.join(email_dir, f"pricelist_{n_chunks + 1:03d}.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(headers)
            for j, row in enumerate(chunk):
                ean = row["code"]
                price = marketsim.market(ean)["price_gbp"]
                cost_usd = round(marketsim.supplier_cost_gbp(ean, price) / 0.79, 2)
                r = marketsim._rng(f"{ean}:emailquirks")
                sku = f"SZH-{start + j:06d}"
                # ~2% deliberately malformed rows exercise the reject path
                bad = r.random()
                if bad < 0.007:
                    w.writerow([sku, row["product_name"], ean, "", "", "100"])  # no price
                elif bad < 0.014:
                    w.writerow([sku, row["product_name"], "N/A", cost_usd, "", "100"])  # bad EAN
                elif bad < 0.02:
                    f.write("#### PRICE VALID UNTIL END OF MONTH ####\n")  # garbage line
                else:
                    w.writerow([
                        sku, row["product_name"], ean, cost_usd,
                        weight_kg(row, ean), r.choice([50, 100, 200, 500]),
                    ])
        n_chunks += 1
    return n_chunks


def ensure_sample(rows: list[dict]) -> None:
    if os.path.exists(SAMPLE):
        return
    os.makedirs(os.path.dirname(SAMPLE), exist_ok=True)
    with open(SAMPLE, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows[:300])
    print(f"committed offline sample -> {SAMPLE}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", choices=SCALES, default=os.environ.get("SCALE", "demo"))
    args = ap.parse_args()
    cfg = SCALES[args.scale]

    total = cfg["api"] + cfg["email"]
    rows = load_or_download(args.scale, total)
    ensure_sample(rows)
    os.makedirs(FEEDS_DIR, exist_ok=True)

    # overlap ~5% of email rows with API EANs so the multi-supplier
    # (same EAN, two suppliers) comparison has real cases to show
    overlap = max(int(cfg["email"] * 0.05), 5)
    api_rows = rows[: cfg["api"]]
    email_rows = rows[cfg["api"] - overlap : cfg["api"] + cfg["email"] - overlap]
    feed = build_api_feed(api_rows)
    with open(os.path.join(FEEDS_DIR, "api_feed.json"), "w") as f:
        json.dump(feed, f)
    n_chunks = build_email_chunks(email_rows, cfg["email_chunk"])

    # Keepa overrides: real Amazon UK data would land here; without a Kaggle
    # dataset configured the mock synthesizes everything deterministically.
    seed_path = os.path.join(FEEDS_DIR, "keepa_seed.json")
    if not os.path.exists(seed_path):
        with open(seed_path, "w") as f:
            json.dump({}, f)

    print(f"scale={args.scale}: api_feed={len(feed)} products, "
          f"email={len(email_rows)} rows in {n_chunks} chunks")


if __name__ == "__main__":
    main()
