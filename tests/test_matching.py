import random

import pytest

from pipeline_shared.matching import Catalogue


def shop(shop_id, name, brand="Acme", description="", price="", currency=""):
    return {"shop_id": shop_id, "name": name, "brand": brand, "description": description,
            "price": price, "currency": currency}


def match(name, *rows, brand="Acme"):
    return Catalogue(rows).match(name, brand)


def test_same_model_number_is_matched_with_the_price_in_gbp():
    result = match("Acme Speedlight Flash - XB600",
                   shop("7", "Acme XB-600 Flash Unit", price="100.00", currency="USD"))
    assert result == {
        "outcome": "matched", "match_reason": "Same model number: XB600",
        "shop_product": {"id": "7", "name": "Acme XB-600 Flash Unit", "price_gbp": 79.0}}


@pytest.mark.parametrize("price, currency", [
    ("", ""), ("n/a", "USD"), ("10", "XYZ"), ("nan", "USD"), ("-1", "USD"), (None, None)])
def test_an_unusable_price_is_null(price, currency):
    result = match("Acme Flash - XB600", shop("7", "Acme Flash - XB600", price=price, currency=currency))
    assert result["outcome"] == "matched"
    assert result["shop_product"]["price_gbp"] is None


def test_similar_title_needs_review():
    result = match("Acme Deluxe Garden Parasol - GP77100",
                   shop("1", "Acme Deluxe Garden Parasol"), shop("2", "Acme Kettle"))
    assert result["outcome"] == "needs_review"
    assert result["shop_product"]["id"] == "1"


def test_unrelated_product_has_no_match():
    assert match("Acme Garden Parasol - GP77100", shop("1", "Bolt Kettle - KT20", "Bolt")) == {
        "outcome": "no_match", "match_reason": "No similar product in the shop's catalogue",
        "shop_product": None}


@pytest.mark.parametrize("offer, listed", [
    ("XB600", "XB601"), ("XB600", "XB600S"), ("XB600S", "XB600"), ("XB600", "XA600"),
    ("XB600", "B600"), ("TR42PZ80U", "TR46PZ80U"), ("1002003", "1002004")])
@pytest.mark.parametrize("shop_name", ["Acme Speedlight Flash - {}", "Acme {} Speedlight Flash"])
def test_model_numbers_one_character_apart_are_never_matched(offer, listed, shop_name):
    result = match(f"Acme Speedlight Flash - {offer}", shop("1", shop_name.format(listed)))
    assert result["outcome"] == "needs_review"


def test_offer_naming_a_shorter_model_number_than_its_own_needs_review():
    result = match("Acme XB600 Flash In Pink - XB600P", shop("1", "Acme XB600 Flash"))
    assert result["outcome"] == "needs_review"


def test_shop_product_listing_a_longer_model_number_needs_review():
    result = match("Acme Flash - XB600", shop("1", "Acme XB-600 Flash - XB600/P"))
    assert result["outcome"] == "needs_review"
    assert "XB600/P" in result["match_reason"]


@pytest.mark.parametrize("offer, listed, difference", [
    ("Acme Black Flash - XB600", "Acme White Flash - XB600", "colour"),
    ("Acme Ink Twin Pack - XB600", "Acme Ink - XB600", "pack size"),
    ("Acme Ink - XB600", "Acme Ink (Pack of 3) - XB600", "pack size"),
    ("Acme 2GB Card - XB600", "Acme 4 GB Card - XB600", "capacity"),
    ("Acme Ink Black", "Acme Ink Black Pack of 3", "")])
def test_a_variant_needs_review(offer, listed, difference):
    result = match(offer, shop("1", listed))
    assert result["outcome"] == "needs_review"
    assert difference in result["match_reason"]


def test_the_right_colour_is_chosen_and_an_unstated_one_needs_review():
    rows = [shop("1", "Acme White Flash - XB600"), shop("2", "Acme Black Flash - XB600")]
    assert match("Acme Black Flash - XB600", *rows)["shop_product"]["id"] == "2"
    result = match("Acme Flash - XB600", *rows)
    assert result["outcome"] == "needs_review"
    assert "more than one version" in result["match_reason"]


@pytest.mark.parametrize("offer, listed, brand", [
    ("Acme Flash - XB600", "Bolt Flash - XB600", "Bolt"),
    ("Acme Headphones - STEREO", "Acme Speaker - STEREO", "Acme"),
    ("Acme Office Suite - 2007", "Acme Office Tools - 2007", "Acme"),
    ("Acme Racing Game - PS3", "Acme Racing Puzzle Game - PS3", "Acme"),
    ("Acme 10/100 Desk Switch", "Acme 10/100 Rack Switch", "Acme"),
    ("Acme Battery - XB600", "Acme Battery for XB600 Flash", "Acme")])
def test_a_weak_shared_code_is_not_matched(offer, listed, brand):
    assert match(offer, shop("1", listed, brand))["outcome"] != "matched"


@pytest.mark.parametrize("offer, reason", [
    ("Acme Soft Case - XB600", "accessory (case)"),
    ("Acme Spare Batteries - XB600", "accessory (battery)"),
    ("Acme Flash XB600 Lens Cap", "accessory (cap)"),
    ("Acme Battery Pack For XB-600 - XB600", "made for that model"),
    ("Acme Wrist Band For XB-600 - XB600", "made for that model"),
    ("Acme Flash XB600 Refurbished", "only one is refurbished"),
    ("Acme Renewed Flash - XB600", "only one is refurbished"),
    ("Acme Used Flash - XB600", "only one is used"),
    ("Acme Pre-Owned Flash - XB600", "only one is used"),
    ("Acme Flash (Open Box) - XB600", "only one is open box")])
def test_an_accessory_or_another_condition_needs_review(offer, reason):
    listed = "Acme Speedlight XB-600 AF Flash Light"
    result = match(offer, shop("1", listed))
    assert result["outcome"] == "needs_review"
    assert result["match_reason"].startswith("Same model number: XB600, but")
    assert reason in result["match_reason"]
    assert match(listed, shop("1", offer))["outcome"] != "matched"


@pytest.mark.parametrize("offer, listed", [
    ("Acme AF Speedlight Accessory - XB600", "Acme Speedlight XB-600 AF Flash Light"),
    ("Acme Soft Case - CS10", "Acme CS10 Carrying Case for XB600"),
    ("Acme Camera Batteries - BT200", "Acme BT-200 Battery"),
    ("Acme Band For XB-600 - XB600", "Acme Wrist Band for XB600 - XB600"),
    ("Acme Refurbished Flash - XB600", "Acme XB600 Flash, Renewed")])
def test_the_same_kind_of_product_is_still_matched(offer, listed):
    assert match(offer, shop("1", listed))["outcome"] == "matched"


@pytest.mark.parametrize("brand", ["", None, "   "])
def test_a_blank_brand_is_read_from_the_name(brand):
    assert match("Acme Flash - XB600", shop("1", "Acme XB600"), brand=brand)["outcome"] == "matched"
    assert match("Flash - XB600", shop("1", "Acme XB600"), brand=brand)["outcome"] == "needs_review"


def test_names_without_a_model_number_match_only_on_the_whole_title():
    rows = [shop("1", "Acme Wooden Chess Board")]
    assert match("Acme Chess Board, Wooden", *rows)["match_reason"] == "Same brand and title"
    assert match("Acme Large Wooden Chess Board", *rows)["outcome"] == "needs_review"


@pytest.mark.parametrize("name", [
    "", None, "   ", "-", " - ", "💡", "名前", "Acmé “Flash” – XB６００", "\x00\n\t", "٣٣٣٣٣ - ٣٣٣٣٣",
    "(((", "Acme " + "9" * 5000 + " pack", "Acme X" + "1" * 5000])
@pytest.mark.parametrize("rows", [[], [shop("1", "Acme Flash - XB600")], [shop("2", "", "")], [{}]])
def test_bad_input_gives_a_valid_result(name, rows):
    for brand in ("Acme", "", None, "名"):
        result = Catalogue(rows).match(name, brand)
        assert result["outcome"] in ("matched", "needs_review", "no_match")
        assert result["match_reason"]
        assert (result["shop_product"] is None) == (result["outcome"] == "no_match")


def test_the_order_of_the_catalogue_does_not_matter():
    rows = [shop(str(i), f"Acme {colour} {kind} - {model}", price=str(i + 1), currency="USD")
            for i, (colour, kind, model) in enumerate(
                (c, k, m) for c in ("Black", "White", "") for k in ("Flash", "Garden Parasol")
                for m in ("XB600", "XB601", "GP77100"))]
    rows.append(shop("3", "Acme Flash - XB600", price="9", currency="USD"))
    offers = ["Acme Flash - XB600", "Acme Black Flash - XB600", "Acme Garden Parasol",
              "Acme White Parasol - GP7710", "Acme Flash - ZZ9999"]
    expected = [Catalogue(rows).match(o, "Acme") for o in offers]
    for seed in range(20):
        random.Random(seed).shuffle(rows)
        catalogue = Catalogue(rows)
        assert [catalogue.match(o, "Acme") for o in offers] == expected
