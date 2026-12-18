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
    ("Acme Ink Twin Pack - XB600", "Acme Ink - XB600", "the pack size differs: the supplier says 2, the shop says nothing"),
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
    ("Acme Soft Case - XB600", "the accessory differs: the supplier says case, the shop says nothing"),
    ("Acme Spare Batteries - XB600", "says battery"),
    ("Acme Flash XB600 Lens Cap", "says cap"),
    ("Acme Battery Pack For XB-600 - XB600", "made for that model"),
    ("Acme Wrist Band For XB-600 - XB600", "made for that model"),
    ("Acme Flash XB600 Refurbished", "says refurbished"),
    ("Acme Renewed Flash - XB600", "says refurbished"),
    ("Acme Used Flash - XB600", "says used"),
    ("Acme Pre-Owned Flash - XB600", "says used"),
    ("Acme Flash (Open Box) - XB600", "says open box")])
def test_an_accessory_or_another_condition_needs_review(offer, reason):
    listed = "Acme Speedlight XB-600 AF Flash Light"
    result = match(offer, shop("1", listed))
    assert result["outcome"] == "needs_review"
    assert result["match_reason"].startswith("Same model number: XB600, but")
    assert reason in result["match_reason"]
    assert match(listed, shop("1", offer))["outcome"] != "matched"


DRILL = "Acme Drill AD5500"


@pytest.mark.parametrize("trait, offer, listed", [
    *(("quantity", f"{DRILL} {words}", DRILL) for words in (
        "4x", "x2", "(x3)", "\u00d72", "4x 500ml", "Multipack", "Bundle", "Value Bundle",
        "Wholesale Lot", "Set", "Kit", "Pair", "Qty 5", "- 4x")),
    *(("pack size", f"{DRILL} {words}", DRILL) for words in (
        "Twin Set", "Wholesale Lot of 10", "Pack of Two", "12 Count")),
    *(("region", f"{DRILL} {words}", DRILL) for words in ("US", "U.K.", "EU Plug", "Japan Version")),
    *(("region", f"Acme Phone V300 {words}", "Acme Phone V300 EU") for words in (
        "US", "UK", "Japan Version")),
    *(("version", f"{DRILL} {words}", DRILL) for words in (
        "V2", "v2.0", "Mk II", "2nd Gen", "Gen 3", "II", "Pro", "Mini", "Plus", "+", "2021", "- V2")),
    ("version", f"{DRILL} V2", f"{DRILL} V3"),
    *(("condition", f"{DRILL} {words}", DRILL) for words in (
        "Damaged", "Display Unit", "Ex-Display", "B-Grade", "Grade A Return", "Returned")),
    ("condition", f"{DRILL} Used", f"{DRILL} Damaged"),
    ("capacity", "Acme 2x4GB Memory - MM400", "Acme 4GB Memory - MM400")])
def test_a_trait_that_differs_needs_review_in_both_directions(trait, offer, listed):
    for name, shop_name in ((offer, listed), (listed, offer)):
        result = match(name, shop("1", shop_name))
        assert result["outcome"] == "needs_review"
        assert f"the {trait} differs: the supplier says" in result["match_reason"]


@pytest.mark.parametrize("offer, listed", [
    ("Acme Knife Set - KS100", "Acme KS100 Kitchen Knife Set"),
    ("Acme Speaker Pair - LS2200", "Acme LS-2200 Speakers (Pair)"),
    ("Acme Drill 2x - AD5500", "Acme AD5500 Drill x2"),
    ("Acme Multi-Pack Ink - IK200", "Acme IK200 Multipack Ink"),
    ("Acme Ink 2-Pack - IK200", "Acme IK200 Ink (Pack of 2)"),
    ("Acme Phone V300 US", "Acme V300 Phone USA Version"),
    ("Acme Router NR1200 V2", "Acme NR1200 Router Version 2"),
    ("Acme Phone 2nd Gen - PH200", "Acme PH200 Phone Generation 2"),
    ("Acme Pro Drill - AD5500", "Acme AD5500 Drill Pro"),
    ("Acme Mini Speaker - MS200", "Acme MS-200 Mini Speaker"),
    ("Acme Plus Router - NR1200", "Acme NR1200+ Router"),
    ("Acme Camera 4x Optical Zoom - CZ400", "Acme CZ400 Camera"),
    ("Acme Binoculars 10x42 - BN100", "Acme BN100 Binoculars"),
    ("Acme Monitor 1920 x 1080 - MN240", "Acme MN240 Monitor"),
    ("Acme Memory 2x4 GB - MM400", "Acme MM400 Memory 2x4GB"),
    ("Acme Headset - HS200", "Acme HS200 Headset")])
def test_ordinary_words_and_shared_traits_still_match_in_both_directions(offer, listed):
    for name, shop_name in ((offer, listed), (listed, offer)):
        assert match(name, shop("1", shop_name))["outcome"] == "matched"


def test_a_brand_that_is_also_a_trait_word_is_not_a_trait():
    listed = shop("1", "UM560 Modem", "US Robotics")
    assert match("US Robotics Modem - UM560", listed, brand="US")["outcome"] == "matched"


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
