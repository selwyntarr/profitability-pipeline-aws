import json

import pytest

import evaluate_matching


def test_evaluation_counts_each_case(monkeypatch):
    outcomes = {
        "right": ("matched", "1"), "second": ("matched", "3"), "wrong": ("matched", "9"),
        "asked": ("needs_review", "1"), "missed": ("no_match", None),
        "hidden ok": ("no_match", None), "hidden asked": ("needs_review", "9"),
        "hidden wrong": ("matched", "9")}

    class FakeCatalogue:
        def __init__(self, rows):
            pass

        def match(self, name, brand):
            outcome, shop_id = outcomes[name]
            return {"outcome": outcome, "shop_product": shop_id and {"id": shop_id}}

    monkeypatch.setattr(evaluate_matching, "Catalogue", FakeCatalogue)
    offers = [{"supplier": "S", "item_number": n, "name": n, "brand": ""} for n in outcomes]
    answers = [{"supplier": "S", "item_number": n, "shop_id": shop_id}
               for n in outcomes for shop_id in ([""] if n.startswith("hidden") else ["1", "3"])]
    assert evaluate_matching.evaluate(offers, [], answers) == {
        "products": 8,
        "automatic_matches": 4, "automatic_matches_right": 2, "automatic_matches_right_pct": 50.0,
        "products_with_a_match": 5, "matches_found": 2, "matches_found_pct": 40.0,
        "matches_missed_as_no_match": 1,
        "sent_to_a_person": 2, "sent_to_a_person_pct": 25.0,
        "sent_to_a_person_with_the_right_suggestion": 1,
        "hidden_match_products": 3, "hidden_match_no_match": 1,
        "hidden_match_sent_to_a_person": 1, "hidden_match_wrongly_matched": 1}


def test_evaluation_rejects_an_offer_without_an_answer():
    with pytest.raises(ValueError, match="no answer for S 1"):
        evaluate_matching.evaluate(
            [{"supplier": "S", "item_number": "1", "name": "Acme", "brand": ""}], [], [])


def test_evaluation_keeps_the_rest_of_the_report(tmp_path, monkeypatch):
    folder, report = tmp_path / "practice", tmp_path / "reports" / "accuracy.json"
    folder.mkdir()
    (folder / "offers.csv").write_text("supplier,item_number,name,brand\nS,1,Acme Flash - XB600,Acme\n")
    (folder / "shop_catalogue.csv").write_text(
        "shop_id,name,brand,description,price,currency\n5,Acme XB600,Acme,,,\n")
    (folder / "answers.csv").write_text("supplier,item_number,product_id,shop_id\nS,1,1,5\n")
    report.parent.mkdir()
    report.write_text('{"scans": {"pages": 3}}')
    monkeypatch.setattr(evaluate_matching, "REPORT", str(report))
    monkeypatch.setattr("sys.argv", ["evaluate_matching.py", str(folder)])
    evaluate_matching.main()
    saved = json.loads(report.read_text())
    assert saved["scans"] == {"pages": 3}
    assert saved["matching"]["part"] == "practice"
    assert saved["matching"]["automatic_matches_right_pct"] == 100.0
