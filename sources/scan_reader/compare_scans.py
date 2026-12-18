"""Score both readers on the same scans, and save the result to data/reports/accuracy.json."""

import difflib
import json
import os
from decimal import Decimal

from make_scans import ROOT, make
from read_scan import MODEL, read_tesseract, read_vision, render_pages
from scan_rows import FIELDS, parse_page

LOOSE_NAME = "name, ignoring spaces"
REPORT = os.path.join(ROOT, "data", "reports", "accuracy.json")


def pair_rows(true_rows: list[dict], read_rows: list[dict]) -> list[tuple[dict, dict]]:
    """Pair true rows with read rows by item number, then by the closest name."""
    by_number = {row["item_number"]: row for row in reversed(read_rows)}
    pairs = [(true, by_number.get(true["item_number"])) for true in true_rows]
    used = {id(read) for _, read in pairs if read}
    spare = [row for row in read_rows if id(row) not in used]
    for i, (true, read) in enumerate(pairs):
        if read is None and spare:
            def closeness(row, name=true["name"]):
                return difflib.SequenceMatcher(None, name, row["name"]).ratio()
            best = max(spare, key=closeness)
            if closeness(best) >= 0.6:
                spare.remove(best)
                pairs[i] = (true, best)
    return [(true, read or {}) for true, read in pairs]


def score(pages: list[dict], answers: list[dict]) -> dict:
    """Count the fields read exactly right, before any price is suggested."""
    correct = dict.fromkeys(FIELDS, 0)
    loose_names = 0
    for page, answer in zip(pages, answers, strict=True):
        for true, read in pair_rows(page["rows"], parse_page(answer["text"])[0]):
            expected = {**true, "price": Decimal(true["price"]), "order_size": int(true["order_size"]),
                        "pack_price": Decimal(true["pack_price"]), "weight_kg": Decimal(true["weight_kg"])}
            for field in FIELDS:
                correct[field] += read.get(field) == expected[field]
            loose_names += read.get("name", "").replace(" ", "") == true["name"].replace(" ", "")
    total = sum(len(page["rows"]) for page in pages)
    return {
        "correct": sum(correct.values()),
        "total": total * len(FIELDS),
        "fields": {field: {"correct": correct[field], "total": total} for field in FIELDS},
        LOOSE_NAME: {"correct": loose_names, "total": total},
        "seconds_per_page": round(sum(a["seconds"] for a in answers) / len(answers), 2),
    }


def save(scans: dict) -> None:
    report = {}
    if os.path.exists(REPORT):
        with open(REPORT, encoding="utf-8") as f:
            report = json.load(f)
    report["scans"] = scans
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    with open(f"{REPORT}.partial", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    os.replace(f"{REPORT}.partial", REPORT)


def table(scans: dict) -> str:
    lines = [f"{'':<24}" + "".join(f"{name:>22}" for name in scans)]
    for label in [*FIELDS, "all fields", LOOSE_NAME, "seconds per page"]:
        cells = []
        for result in scans.values():
            if "error" in result:
                cells.append("not scored")
            elif label == "seconds per page":
                cells.append(f"{result['seconds_per_page']:.2f}")
            else:
                count = result["fields"].get(label) or result.get(label, result)
                cells.append(f"{count['correct']}/{count['total']} "
                             f"({count['correct'] / count['total']:.1%})")
        lines.append(f"{label:<24}" + "".join(f"{cell:>22}" for cell in cells))
    lines += [f"{name} wasn't scored. {result['error']}"
              for name, result in scans.items() if "error" in result]
    return "\n".join(lines)


def main() -> None:
    pdf_path, pages = make()
    images = render_pages(pdf_path)
    scans = {}
    for name, read in (("tesseract", read_tesseract), (MODEL.split("/")[1], read_vision)):
        answers, error = read(images)
        scans[name] = {"error": error} if None in answers else score(pages, answers)
    save(scans)
    print(table(scans))
    print(f"saved -> {REPORT}")


if __name__ == "__main__":
    main()
