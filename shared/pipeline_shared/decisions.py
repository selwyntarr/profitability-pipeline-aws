"""What people decided on the Review page, and whether each answer still fits.

Every answer names its question and what it was about: the suggested shop
product's ID, or the supplier's price.
"""

import math

ANSWERS = {"match": ("same", "different", "not_sure"), "price": ("price", "not_sure")}


def supplier_price(product: dict) -> str:
    """Return the supplier's own price as text, to see later whether it has changed."""
    return f"{float(product['unit_cost_original'])} {product['currency_original']}"


def newest_answers(decision: dict | None) -> dict[str, dict]:
    """Return the newest answer to each question, or raise ValueError if one can't be used."""
    newest = {}
    for answer in [*decision["previous"], decision] if decision else []:
        question, choice, price = (answer.get(k) for k in ("question", "decision", "price_gbp"))
        usable = choice in ANSWERS.get(question, ()) and answer.get("about")
        if choice == "price":
            usable = usable and isinstance(price, (int, float)) and 0 < price < math.inf
        if not usable:
            raise ValueError(f"unusable decision: {answer!r}")
        newest[question] = answer
    return newest


def answer_price(product: dict, answer: dict | None) -> tuple[float, bool]:
    """Return the cost in GBP, and whether a person still has to check it."""
    cost, waiting = product["unit_cost_gbp"], product["needs_review"]
    if answer:
        fits = answer["about"] == supplier_price(product)
        if answer["decision"] == "price":
            return (answer["price_gbp"], False) if fits else (cost, True)
        waiting = waiting or fits
    return cost, waiting


def answer_match(match: dict, answer: dict | None) -> dict:
    """Apply a person's answer to the matching result."""
    shop = match["shop_product"]
    if not answer or not shop:
        return match
    choice = answer["decision"]
    if answer["about"] != shop["id"]:
        if choice != "same":
            return match
        return {**match, "outcome": "needs_review", "match_reason":
                f"Someone said Same, but the suggestion has changed since. {match['match_reason']}"}
    if choice == "same":
        return {**match, "outcome": "matched", "match_reason": "Someone checked it and said Same"}
    if choice == "different":
        return {"outcome": "no_match", "shop_product": None,
                "match_reason": f"Someone checked it and said it isn't {shop['name']}"}
    return {**match, "outcome": "needs_review"}
