"""Score the matching rules on a folder of answered offers (make evaluate-matching)."""

import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.join(
    ROOT := os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shared"))
from pipeline_shared.matching import Catalogue

os.environ.setdefault("CONFIG_DIR", os.path.join(ROOT, "config"))
REPORT = os.path.join(ROOT, "data", "reports", "accuracy.json")


def _percent(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def evaluate(offers: list[dict], shop_rows: list[dict], answers: list[dict]) -> dict:
    right_ids = defaultdict(set)
    for a in answers:
        right_ids[a["supplier"], a["item_number"]].update({a["shop_id"]} - {""})
    catalogue = Catalogue(shop_rows)
    visible, hidden, right, right_suggestions = Counter(), Counter(), 0, 0
    for offer in offers:
        key = offer["supplier"], offer["item_number"]
        if key not in right_ids:
            raise ValueError(f"no answer for {key[0]} {key[1]}")
        result = catalogue.match(offer["name"], offer["brand"])
        (visible if right_ids[key] else hidden)[result["outcome"]] += 1
        if result["shop_product"] and result["shop_product"]["id"] in right_ids[key]:
            right += result["outcome"] == "matched"
            right_suggestions += result["outcome"] == "needs_review"
    matched = visible["matched"] + hidden["matched"]
    review = visible["needs_review"] + hidden["needs_review"]
    return {
        "products": len(offers),
        "automatic_matches": matched,
        "automatic_matches_right": right,
        "automatic_matches_right_pct": _percent(right, matched),
        "products_with_a_match": visible.total(),
        "matches_found": right,
        "matches_found_pct": _percent(right, visible.total()),
        "matches_missed_as_no_match": visible["no_match"],
        "sent_to_a_person": review,
        "sent_to_a_person_pct": _percent(review, len(offers)),
        "sent_to_a_person_with_the_right_suggestion": right_suggestions,
        "hidden_match_products": hidden.total(),
        "hidden_match_no_match": hidden["no_match"],
        "hidden_match_sent_to_a_person": hidden["needs_review"],
        "hidden_match_wrongly_matched": hidden["matched"],
    }


def save(result: dict, path: str) -> None:
    report = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            report = json.load(f)
    report["matching"] = result
    os.makedirs(os.path.dirname(path), exist_ok=True)
    partial = f"{path}.partial"
    with open(partial, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    os.replace(partial, path)


def _read(folder: str, name: str) -> list[dict]:
    with open(os.path.join(folder, name), encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", help="holds offers.csv, shop_catalogue.csv and answers.csv")
    folder = parser.parse_args().folder
    part = os.path.basename(os.path.abspath(folder))
    try:
        r = evaluate(*(_read(folder, f"{n}.csv") for n in ("offers", "shop_catalogue", "answers")))
        save({"part": part, **r}, REPORT)
    except (OSError, ValueError) as exc:
        sys.exit(f"ERROR: could not measure matching on {folder}: {exc}")
    print(f"""Matching on {part}: {r['products']} supplier products
  automatic matches that were right: {r['automatic_matches_right']} of {r['automatic_matches']} ({r['automatic_matches_right_pct']}%)
  products with a match that were found: {r['matches_found']} of {r['products_with_a_match']} ({r['matches_found_pct']}%)
  sent to a person: {r['sent_to_a_person']} ({r['sent_to_a_person_pct']}%), {r['sent_to_a_person_with_the_right_suggestion']} with the right product suggested
  hidden-match products: {r['hidden_match_products']}: {r['hidden_match_no_match']} no match, {r['hidden_match_sent_to_a_person']} sent to a person, {r['hidden_match_wrongly_matched']} wrongly matched
saved -> {REPORT}""")


if __name__ == "__main__":
    main()
