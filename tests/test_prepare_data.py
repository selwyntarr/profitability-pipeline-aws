import csv
import hashlib
import io
import json
import urllib.error
import zipfile
from pathlib import Path

import pytest

import prepare_data
from pipeline_shared import fx, normalize

PARTS = ("practice", "final_test")


def make_zip():
    ids = [prepare_data.SHOWCASE_ID, *(str(i) for i in range(1, 100))]
    abt = "id,name,description,price\n" + "".join(
        f'{i},Acme Caf\u00e9 Gadget - G{i},Made up,"{"" if n % 3 else "$1,050.00"}"\n'
        for n, i in enumerate(ids))
    buy = "id,name,description,manufacturer,price\n" + "".join(
        f'{9000 + int(i)},Gadget G{i},Made up,ACME,{"" if n % 2 else "$80.50"}\n'
        for n, i in enumerate(ids))
    pairs = [(i, 9000 + int(i)) for i in ids] + [("1", 9002), ("3", 9004), ("4", 9005)]
    mapping = "idAbt,idBuy\n" + "".join(f"{a},{b}\n" for a, b in pairs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, text in (("Abt.csv", abt), ("Buy.csv", buy),
                           ("abt_buy_perfectMapping.csv", mapping)):
            archive.writestr(name, text.encode("latin-1"))
    return buf.getvalue()


@pytest.fixture
def seed(tmp_path, monkeypatch):
    content = make_zip()
    monkeypatch.setattr(prepare_data, "DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(prepare_data, "DATASET_SHA256", hashlib.sha256(content).hexdigest())
    monkeypatch.setattr(prepare_data.urllib.request, "urlopen",
                        lambda *args, **kwargs: io.BytesIO(content))
    return tmp_path / "data"


def files_in(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_two_runs_write_identical_files(seed):
    prepare_data.main()
    first = files_in(seed)
    prepare_data.main()
    assert files_in(seed) == first


def test_nothing_is_in_both_practice_and_final_test(seed):
    prepare_data.main()
    product, offer, shop = (
        [{row[column] for row in read(seed / part / "answers.csv")} - {""} for part in PARTS]
        for column in ("product_id", "item_number", "shop_id"))
    catalogue = [{r["shop_id"] for r in read(seed / part / "shop_catalogue.csv")} for part in PARTS]
    offer_rows = [{r["item_number"] for r in read(seed / part / "offers.csv")} for part in PARTS]
    for practice, final_test in (product, offer, shop, catalogue, offer_rows):
        assert practice and final_test
        assert not practice & final_test
    assert offer_rows == offer
    assert catalogue == shop
    assert len(product[0] | product[1]) == 100
    assert 0.55 < len(product[0]) / 100 < 0.65
    all_offers = {r["item_number"] for p in (seed / "offers").iterdir() for r in read(p)}
    assert offer[0] | offer[1] == all_offers


def test_products_matched_to_the_same_shop_product_stay_together(seed):
    prepare_data.main()
    parts = [{r["product_id"] for r in read(seed / part / "answers.csv")} for part in PARTS]
    for linked in ({"1", "2"}, {"3", "4", "5"}):
        assert any(linked <= part for part in parts)


def test_a_fifth_of_products_have_no_shop_match(seed):
    prepare_data.main()
    unmatched = {r["product_id"] for part in PARTS
                 for r in read(seed / part / "answers.csv") if not r["shop_id"]}
    assert 15 <= len(unmatched) <= 25


def test_showcase_product_is_sold_by_all_six_at_different_prices(seed):
    prepare_data.main()
    items = {r["item_number"] for r in read(seed / "practice" / "answers.csv")
             if r["product_id"] == prepare_data.SHOWCASE_ID and r["shop_id"]}
    offers = [r for r in read(seed / "practice" / "offers.csv") if r["item_number"] in items]
    assert {r["source"] for r in offers} == set(prepare_data.SUPPLIERS)
    assert len({r["supplier"] for r in offers}) == 6
    assert len({round(fx.to_gbp(float(r["price"]), r["currency"])) for r in offers}) == 6
    assert {r["source"]: r["currency"] for r in offers if r["currency"] != "GBP"} == {
        "api": "USD", "file_drop": "EUR"}


def test_thirty_products_have_two_to_six_suppliers(seed):
    prepare_data.main()
    suppliers = {}
    for part in PARTS:
        for row in read(seed / part / "answers.csv"):
            suppliers.setdefault(row["product_id"], set()).add(row["supplier"])
    shared = [len(s) for s in suppliers.values() if len(s) > 1]
    assert len(shared) == 30 and set(shared) == {2, 3, 4, 5, 6}


def test_every_offer_passes_the_shared_parser(seed):
    prepare_data.main()
    for source in prepare_data.SUPPLIERS:
        text = (seed / "offers" / f"{source}.csv").read_text(encoding="utf-8")
        records, rejects = normalize.parse(source, text)
        assert records and not rejects
    api_items = [r["item_number"] for r in json.loads((seed / "feeds" / "api_feed.json").read_text())]
    assert api_items == [r["item_number"] for r in read(seed / "offers" / "api.csv")]


def test_shop_price_is_left_blank_when_the_dataset_has_none(seed):
    prepare_data.main()
    prices = [(r["price"], r["currency"]) for r in read(seed / "shop_catalogue.csv")]
    assert set(prices) == {("80.50", "USD"), ("", "")}


def test_sales_data_covers_every_shop_product_with_a_price(seed):
    prepare_data.main()
    feed = json.loads((seed / "feeds" / "keepa_seed.json").read_text())
    priced = {r["shop_id"] for r in read(seed / "shop_catalogue.csv") if r["price"]}
    assert feed == {shop_id: {"price_gbp": 63.59} for shop_id in priced}


@pytest.mark.parametrize("content", [None, b"<html>sign in to the wifi</html>"])
def test_failed_download_stops_with_a_message_and_no_files(seed, monkeypatch, content):
    def urlopen(*args, **kwargs):
        if content is None:
            raise urllib.error.URLError("no internet")
        return io.BytesIO(content)

    monkeypatch.setattr(prepare_data.urllib.request, "urlopen", urlopen)
    with pytest.raises(SystemExit) as stop:
        prepare_data.main()
    assert "could not prepare the Abt-Buy dataset" in str(stop.value.code)
    assert not seed.exists()
