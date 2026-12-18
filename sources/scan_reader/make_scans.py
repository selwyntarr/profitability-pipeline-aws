"""Print a supplier's price list as a crooked, faint, image-only PDF."""

import csv
import os
import random
import time
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEMO_PRODUCTS = os.path.join(ROOT, "data", "offers", "email_scan.csv")
EXAMPLE_PRODUCTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "example_products.csv")
SCAN_DIR = os.path.join(ROOT, "data", "scans")

SEED = "scan-v1"
ROWS_PER_PAGE = 24
PAGE_SIZE = (1754, 1240)
DPI = 150
COLUMNS = {
    "item_number": ("Item no.", 90),
    "name": ("Description", 230),
    "price": ("Unit price", 1200),
    "order_size": ("Pack size", 1320),
    "pack_price": ("Pack price", 1425),
    "weight_kg": ("Weight kg", 1570),
}
TOP, LINE_HEIGHT = 190, 40
PAPER, INK = 225, 120


def plan_pages(products: list[dict]) -> list[dict]:
    """Split products into pages and choose one unit price to smudge on each."""
    rng = random.Random(f"{SEED}:smudges")
    pages = []
    for start in range(0, len(products), ROWS_PER_PAGE):
        rows = [{
            "item_number": p["item_number"],
            "name": " ".join(p["name"].split()),
            "price": p["price"],
            "order_size": p["order_size"],
            "pack_price": str(Decimal(p["price"]) * int(p["order_size"])),
            "weight_kg": f"{Decimal(p['weight_kg']):.3f}",
        } for p in products[start:start + ROWS_PER_PAGE]]
        pages.append({"rows": rows, "smudged": rng.choice(rows)["item_number"]})
    return pages


def draw_page(page: dict, number: int):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    rng = random.Random(f"{SEED}:page:{number}")
    image = Image.new("L", PAGE_SIZE, PAPER)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(20)
    draw.text((90, 60), "Oldbridge Stores - trade price list", INK, ImageFont.load_default(30))
    draw.text((90, 105), f"All prices in GBP. Page {number}", INK, font)
    for heading, x in COLUMNS.values():
        draw.text((x, TOP - LINE_HEIGHT), heading, INK, font)
    for i, row in enumerate(page["rows"]):
        y = TOP + i * LINE_HEIGHT
        for column, (_, x) in COLUMNS.items():
            draw.text((x, y), row[column], INK, font)
        if row["item_number"] == page["smudged"]:
            x = COLUMNS["price"][1]
            box = (x - 10, y - 4, x + 110, y + 28)
            image.paste(image.crop(box).filter(ImageFilter.GaussianBlur(7)), box)
    count = f"{len(page['rows'])} items"
    draw.text((COLUMNS["item_number"][1], TOP + len(page["rows"]) * LINE_HEIGHT), count, INK, font)
    noise = Image.frombytes("L", PAGE_SIZE, rng.randbytes(PAGE_SIZE[0] * PAGE_SIZE[1]))
    angle = rng.choice([-1, 1]) * rng.uniform(0.6, 1.5)
    image = image.rotate(angle, Image.Resampling.BICUBIC, fillcolor=PAPER)
    return Image.blend(image, noise, 0.2).filter(ImageFilter.GaussianBlur(0.7))


def make() -> tuple[str, list[dict]]:
    """Write the scan, and return its path with the true values of each page."""
    source = DEMO_PRODUCTS if os.path.exists(DEMO_PRODUCTS) else EXAMPLE_PRODUCTS
    with open(source, encoding="utf-8", newline="") as f:
        pages = plan_pages(list(csv.DictReader(f)))
    images = [draw_page(page, number) for number, page in enumerate(pages, 1)]
    os.makedirs(SCAN_DIR, exist_ok=True)
    pdf_path = os.path.join(SCAN_DIR, "pricelist_scan.pdf")
    images[0].save(pdf_path, save_all=True, append_images=images[1:], resolution=DPI,
                   creationDate=time.gmtime(0), modDate=time.gmtime(0))
    print(f"made {len(pages)} scanned pages from {os.path.relpath(source, ROOT)} -> {pdf_path}")
    return pdf_path, pages


if __name__ == "__main__":
    make()
