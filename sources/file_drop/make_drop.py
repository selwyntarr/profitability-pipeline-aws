"""Simulates the supplier's file drop: writes data/offers/file_drop.csv the way
the supplier would send it, plus one made-up product that is sent twice."""

import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OFFERS = os.path.join(ROOT, "data", "offers", "file_drop.csv")
DROP = os.path.join(ROOT, "data", "drop", "lindenhof_offers.csv")
COLUMNS = ["item_number", "name", "brand", "price", "currency", "weight_kg", "order_size"]
SENT_TWICE = {
    "item_number": "LDH-9999", "name": "Made-up product sent twice", "brand": "",
    "price": "1234.50", "currency": "EUR", "weight_kg": "0.5", "order_size": "10",
}


def main() -> None:
    try:
        with open(OFFERS, newline="", encoding="utf-8") as f:
            offers = list(csv.DictReader(f))
    except FileNotFoundError:
        sys.exit(f"ERROR: {OFFERS} not found; run make seed")
    os.makedirs(os.path.dirname(DROP), exist_ok=True)
    with open(DROP, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, COLUMNS, delimiter=";", extrasaction="ignore")
        writer.writeheader()
        for offer in [*offers, SENT_TWICE, SENT_TWICE]:
            price = f"{float(offer['price']):,.2f}".translate(str.maketrans(",.", ".,"))
            writer.writerow({**offer, "price": price,
                             "weight_kg": offer["weight_kg"].replace(".", ",")})
    print(f"dropped {len(offers) + 2} rows -> {DROP}")


if __name__ == "__main__":
    main()
