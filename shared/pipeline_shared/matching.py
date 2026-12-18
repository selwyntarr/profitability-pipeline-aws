"""Rules that find a supplier's product in the shop's catalogue.

Prepare a Catalogue once, then call match for each product. A wrong match is
worse than a missed one, so anything uncertain is returned as needs_review.
"""

import math
import re
import unicodedata
from collections import Counter, defaultdict

from . import fx

REVIEW_TITLE_SCORE = 0.45

_STOP_WORDS = {"a", "an", "and", "by", "finish", "for", "in", "of", "or", "the", "to", "with"}
_COLOURS = {c: c for c in (
    "aqua", "beige", "black", "blue", "bronze", "brown", "cyan", "gold", "green", "grey",
    "magenta", "orange", "pink", "purple", "red", "silver", "white", "yellow",
)} | {"blk": "black", "gray": "grey", "graphite": "grey"}
_PACK_WORDS = {"single": 1, "twin": 2, "double": 2, "triple": 3, "two": 2, "three": 3, "four": 4}
_PACK = re.compile(
    rf"\b(\d{{1,4}}|{'|'.join(_PACK_WORDS)})[\s-]*(?:pack|pk|pcs?|pieces?|count|ct)\b"
    rf"|\b(?:pack|set|box|case)\s+of\s+(\d{{1,4}}|{'|'.join(_PACK_WORDS)})\b")
_CAPACITY = re.compile(r"\b(\d+(?:\.\d+)?)\s*(gb|tb|mb)\b")
_NOT_A_MODEL = re.compile(
    r"\d{1,6}(?:x|k|v|w|mm|cm|m|ft|in|inch|lb|kg|g|oz|hz|khz|mhz|ghz|gb|tb|mb|rpm|mah|ms|ml|disc"
    r"|port|line|pack|channel|hour|watt|way|cup|speed|pc|pcs|pk|ct|st|nd|rd|th)"
    r"|(?:480|576|720|1080)[ip]|80211[a-z]*|(?:19|20)\d\d"
    r"|(?:cat|core|ddr|gen|mark|mk|mp|mpeg|ps|series|type|usb|v|ver|version|vol)\d{1,2}")
_RATIO = re.compile(r"\d[.:/]\d|^f/", re.I)
_ACCESSORY = re.compile(
    r"\b(adapter|adaptor|bag|battery|batterie|bracket|bulb|cable|cap|case|charger|cord|cover|cradle|diffuser|dock"
    r"|filter|grip|holder|holster|hood|lamp|mount|pouch|protector|remote|replacement|skin|sleeve|stand|strap|stylus"
    r"|tripod)(?:es|s)?\b")
_CONDITIONS = {
    "refurbished": re.compile(
        r"\b(?:refurb(?:ished)?|renewed|recertified|reconditioned|remanufactured)\b"),
    "used": re.compile(r"\b(?:used|pre[\s-]?owned|second[\s-]?hand)\b"),
    "open box": re.compile(r"\bopen(?:ed)?[\s-]?box\b"),
}
_OTHER_PRODUCT = re.compile(r"\b(?:for|fits|replaces|compatible|works|requires|with)\b", re.I)


def _plain(text) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _ending_model(name: str) -> str:
    """Return the model number written after the last dash of a name, if any."""
    parts = re.split(r"\s-+\s+|-+\s+", name)
    ending, key = parts[-1], _key(parts[-1])
    if len(parts) == 1 or re.search(r"\s", ending) or _NOT_A_MODEL.fullmatch(key):
        return ""
    if re.search(r"\d", key):
        return ending if len(key) >= (4 if key.isdigit() else 3) else ""
    return ending if len(key) >= 5 and ending.isupper() else ""


def _models(text: str) -> tuple[dict[str, str], dict[str, str]]:
    """Return the model numbers written as one word, and those split by a space."""
    whole, split = {}, {}
    words = [w for w in re.split(r"[\s,;()\[\]\"]+", _OTHER_PRODUCT.split(text)[0]) if _key(w)]
    for i, word in enumerate(words):
        key = _key(word)
        shortest = 4 if re.search(r"[a-z]", key) else 5
        if re.search(r"\d", key) and len(key) >= shortest and not (
                _RATIO.search(word) or _NOT_A_MODEL.fullmatch(key)):
            whole.setdefault(key, word)
        for following in words[i + 1:i + 3]:
            if (word[-1].isdigit() and following[0].isdigit()) or re.search(r"[a-hj-z]", word + following):
                break
            word = f"{word} {following}"
            key = _key(word)
            if re.search(r"\d", key) and len(key) >= 4 and not _NOT_A_MODEL.fullmatch(key):
                split.setdefault(key, word)
    return whole, split


def _one_character_apart(a: str, b: str) -> bool:
    a, b = sorted((a, b), key=len)
    if a == b or len(b) - len(a) > 1:
        return False
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), len(a))
    return a[i + (len(a) == len(b)):] == b[i + 1:]


def _similar(a: str, b: str) -> bool:
    return a != b and min(len(a), len(b)) >= 4 and (
        a.startswith(b) or b.startswith(a) or _one_character_apart(a, b))


def _same_series(a: str, b: str) -> bool:
    """Tell whether two different model numbers follow one numbering scheme."""
    prefix_a, prefix_b = re.match(r"[a-z]*", a)[0], re.match(r"[a-z]*", b)[0]
    return prefix_a == prefix_b and (len(prefix_a) >= 2 or len(a) == len(b))


def _price_gbp(row: dict) -> float | None:
    try:
        price = float(row.get("price") or "")
        return round(fx.to_gbp(price, row.get("currency")), 2) if 0 < price < math.inf else None
    except (TypeError, ValueError):
        return None


class _Product:
    def __init__(self, name, brand, description=""):
        name, brand, description = _plain(name), _plain(brand), _plain(description)
        own_name = _OTHER_PRODUCT.split(name)[0]
        words = _words(f"{brand} {own_name}")
        self.brand_keys = set(words) | {a + b for a, b in zip(words, words[1:])}
        self.first_words = {w[0] for w in (_words(brand), _words(name)) if w}
        self.brand = (_words(brand) or [""])[0]
        self.brands = {self.brand, "".join(_words(name)[:2])} if brand else self.first_words
        self.title = set(_words(name)) - _STOP_WORDS
        self.model = _ending_model(name)
        self.whole, self.split = _models(name)
        if self.model:
            self.whole[_key(self.model)] = self.model
        before_model = name[:len(name) - len(self.model)]
        self.made_for = {k for part in _OTHER_PRODUCT.split(before_model)[1:]
                         for found in _models(part) for k in found}
        self.accessories = {w.replace("batterie", "battery").replace("adaptor", "adapter")
                            for w in _ACCESSORY.findall(name.lower())}
        self.conditions = {c for c, words in _CONDITIONS.items() if words.search(name.lower())}
        self.described = {k: v for found in _models(description) for k, v in found.items()}
        texts = (name.lower(), description.lower())
        self.colours = self._first(texts, lambda t: {_COLOURS[w] for w in _words(t) if w in _COLOURS})
        self.capacities = self._first(texts, lambda t: set(_CAPACITY.findall(t)))
        self.packs = self._first(texts, lambda t: {
            _PACK_WORDS.get(n) or int(n) for found in _PACK.findall(t) for n in found if n}) - {1}

    @staticmethod
    def _first(texts, find):
        return next(filter(None, map(find, texts)), set())

    def difference(self, other: "_Product") -> str:
        if bool(self.accessories) != bool(other.accessories):
            return f"only one looks like an accessory ({', '.join(sorted(self.accessories | other.accessories))})"
        if self.accessories and not self.accessories & other.accessories:
            return "they look like different accessories"
        if self.conditions != other.conditions:
            return f"only one is {sorted(self.conditions ^ other.conditions)[0]}"
        if self.colours and other.colours and self.colours != other.colours:
            return "the colour is different"
        if self.capacities and other.capacities and not self.capacities & other.capacities:
            return "the capacity is different"
        if self.packs != other.packs:
            return "the pack size is different"
        return ""


class Catalogue:
    """The shop's products, prepared once so that many products can be matched."""

    def __init__(self, rows):
        rows = sorted(rows, key=lambda r: [str(r.get(c) or "") for c in (
            "shop_id", "name", "brand", "description", "price", "currency")])
        self._items, self._by_key = [], defaultdict(set)
        for i, row in enumerate(rows):
            item = _Product(row.get("name"), row.get("brand"), row.get("description"))
            self._items.append((item, {
                "id": row.get("shop_id"), "name": row.get("name"), "price_gbp": _price_gbp(row)}))
            for key in item.brand_keys | {*item.whole, *item.split, *item.described}:
                self._by_key[key].add(i)
        counts = Counter(word for item, _ in self._items for word in item.title)
        self._weight = {w: math.log((1 + len(rows)) / n) for w, n in counts.items()}
        self._rare = math.log(1 + len(rows))

    def _title_score(self, offer: _Product, item: _Product) -> float:
        def total(words):
            return math.fsum(self._weight.get(w, self._rare) for w in words)
        both = total(offer.title) + total(item.title)
        return 2 * total(offer.title & item.title) / both if both else 0.0

    def _judge(self, offer: _Product, item: _Product, score: float) -> tuple[int, str]:
        """Return how strong a candidate is (3 matches, 0 is unrelated) and why."""
        same_brand = bool(offer.brands & (item.brand_keys if offer.brand else item.first_words))
        models = [_key(offer.model)] if offer.model else list(offer.whole)
        item_models = {**item.described, **item.split, **item.whole}
        shared = sorted(k for k in models if k in item_models)
        if shared:
            model = shared[0]
            reason = f"Same model number: {offer.whole[model]}"
            others = sorted(k for k in item.whole if _similar(k, model) and not model.startswith(k))
            if not same_brand:
                return 2, f"{reason}, but the brand is not the same"
            if len(models) > 1:
                return 2, f"{reason}, but the supplier's name has other model numbers"
            if others:
                return 2, f"{reason}, but the shop also lists {item.whole[others[0]]}"
            if (model in offer.made_for) != (model in item.made_for):
                return 2, f"{reason}, but only one says it is made for that model"
            if model.isalpha():
                return 2, f"Same ending, {offer.whole[model]}, but it may not be a model number"
            difference = offer.difference(item)
            return (2, f"{reason}, but {difference}") if difference else (3, reason)
        if not same_brand:
            return 0, ""
        if not offer.whole and not item.whole and offer.title == item.title:
            difference = offer.difference(item)
            return (2, f"Same title, but {difference}") if difference else (3, "Same brand and title")
        body = sorted(k for k in offer.whole if k in item_models)
        if body:
            return 2, f"The supplier's name mentions {offer.whole[body[0]]}, but its model number is {offer.model}"
        close = sorted((a, b) for a in offer.whole for b in item.whole if _similar(a, b))
        if close:
            a, b = close[0]
            return 1, f"Similar model numbers: {offer.whole[a]} and {item.whole[b]}"
        if score >= REVIEW_TITLE_SCORE and not any(
                _same_series(a, b) for a in offer.whole for b in item.whole):
            return 1, "Similar title, but no shared model number"
        return 0, ""

    def match(self, name, brand=None) -> dict:
        """Find the shop product for one supplier product."""
        offer = _Product(name, brand)
        found = set().union(*(self._by_key.get(k, ()) for k in sorted(offer.brands | set(offer.whole))))
        candidates = []
        for i in sorted(found):
            item, shop_product = self._items[i]
            score = self._title_score(offer, item)
            strength, reason = self._judge(offer, item, score)
            if strength:
                candidates.append((-strength, -score, i, reason, item, shop_product))
        if not candidates:
            return {"outcome": "no_match", "match_reason": "No similar product in the shop's catalogue",
                    "shop_product": None}
        best = min(candidates, key=lambda c: c[:3])
        outcome, reason = "matched" if best[0] == -3 else "needs_review", best[3]
        if outcome == "matched" and any(
                c[0] == -3 and best[4].difference(c[4]) for c in candidates):
            outcome, reason = "needs_review", f"{reason}, but the shop has more than one version"
        return {"outcome": outcome, "match_reason": reason, "shop_product": dict(best[5])}
