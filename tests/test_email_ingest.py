import csv
import io
import json
import re
import socket
import socketserver
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import boto3
import openpyxl
import pdfplumber
import pytest
from botocore.exceptions import ClientError

from pipeline_shared import normalize
from test_missing_feeds import ROOT

sys.path.insert(0, str(ROOT / "sources" / "email_ingest"))
import generate_emails
import parse_inbox
import price_lists

HARBOUR, CASTLE = "sales@harbour-trading.example", "sales@castle-supplies.example"
INGESTED = tuple(json.loads(
    re.search(r"for_each = toset\((\[.*?\])\)", (ROOT / "infra" / "s3.tf").read_text()).group(1)))


class SmtpHandler(socketserver.StreamRequestHandler):
    """Accept mail the way an SMTP server does, and keep it in the inbox."""

    def handle(self):
        self.wfile.write(b"220 fake\r\n")
        while line := self.rfile.readline():
            command = line[:4].upper().strip()
            if command == b"DATA":
                self.wfile.write(b"354 go\r\n")
                lines = []
                while (line := self.rfile.readline()) != b".\r\n":
                    lines.append(line.removeprefix(b"."))
                self.server.inbox.append(b"".join(lines))
            self.wfile.write(b"221 bye\r\n" if command == b"QUIT" else b"250 ok\r\n")
            if command == b"QUIT":
                return


class MailpitHandler(BaseHTTPRequestHandler):
    """Answer the two Mailpit API calls that the reader uses, newest email first."""

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/api/v1/messages":
            query = {name: int(values[0]) for name, values in parse_qs(url.query).items()}
            newest = list(enumerate(self.server.inbox))[::-1]
            page = newest[query["start"]:query["start"] + query["limit"]]
            body = json.dumps({"messages": [self.summary(i, raw) for i, raw in page]}).encode()
        else:
            body = self.server.inbox[int(re.fullmatch(r"/api/v1/message/(\d+)/raw", url.path)[1])]
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def summary(self, number, raw):
        headers = dict(re.findall(r"^(From|Subject|Message-ID): (.*?)\r?$", raw.decode("latin-1"), re.M))
        return {"ID": str(number), "MessageID": headers["Message-ID"].strip("<>"),
                "From": {"Name": "", "Address": headers["From"]}, "Subject": headers["Subject"]}

    def log_message(self, *args):
        pass


@contextmanager
def serve(server_class, handler, inbox):
    with server_class(("127.0.0.1", 0), handler) as server:
        server.inbox = inbox
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()


@pytest.fixture
def inbox(monkeypatch):
    emails = []
    with serve(socketserver.ThreadingTCPServer, SmtpHandler, emails) as smtp, \
            serve(ThreadingHTTPServer, MailpitHandler, emails) as api:
        monkeypatch.setattr(generate_emails, "SMTP_HOST", "127.0.0.1")
        monkeypatch.setattr(generate_emails, "SMTP_PORT", smtp)
        monkeypatch.setattr(parse_inbox, "MAILPIT_URL", f"http://127.0.0.1:{api}")
        yield emails


class FakeS3:
    def __init__(self):
        self.objects, self.puts, self.fail_at = {}, 0, None

    def put_object(self, Bucket, Key, Body):
        self.puts += 1
        if self.puts == self.fail_at:
            raise ClientError({"Error": {"Code": "500", "Message": "S3 is down"}}, "PutObject")
        self.objects[Key] = Body

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return self

    def paginate(self, Bucket, Prefix):
        yield {}
        for key in sorted(self.objects):
            if key.startswith(Prefix):
                yield {"Contents": [{"Key": key}]}

    def landed(self):
        return {key: body for key, body in self.objects.items() if key.startswith(INGESTED)}

    def records(self):
        return [json.loads(body) for key, body in self.objects.items() if key.endswith(".json")]


@pytest.fixture
def s3(monkeypatch):
    fake = FakeS3()
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: fake)
    return fake


def ingest(s3):
    """Upsert every landed CSV by product ID, as the ingest Lambda does."""
    products, rejects = {}, []
    for key, body in s3.landed().items():
        records, rejected = normalize.parse(key.split("/")[0], body.decode())
        products |= {record.product_id: record for record in records}
        rejects += rejected
    return products, rejects


def offers(count, source, supplier):
    return [{
        "supplier": supplier, "source": source, "item_number": f"TST-{n:04d}",
        "name": f'Widget & <Co> 24" with a long description that has to wrap - no. {n}',
        "brand": "Acme" if n % 2 else "", "price": f"{1000 + n}.50", "currency": "GBP",
        "weight_kg": f"0.{n:03d}", "order_size": "50", "original_file": "seed", "original_row": n,
        "needs_review": "false",
    } for n in range(1, count + 1)]


@pytest.fixture
def demo_offers(tmp_path, monkeypatch):
    monkeypatch.setattr(generate_emails, "OFFERS_DIR", str(tmp_path))
    made = {"email": offers(3, "email", "Harbour-Trading"),
            "email_pdf": offers(60, "email_pdf", "Castle-Supplies")}
    for source, rows in made.items():
        with open(tmp_path / f"{source}.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, normalize.COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
    return made


def excel(rows, title="Made-up price list"):
    workbook = openpyxl.Workbook()
    for row in [[title], list(price_lists.HEADINGS.values()), *rows]:
        workbook.active.append(row)
    buf = io.BytesIO()
    workbook.save(buf)
    return buf.getvalue()


def send(inbox, *emails):
    inbox += [bytes(email) for email in emails]


def test_both_lists_arrive_whole_and_the_bad_emails_are_recorded_and_skipped(
        inbox, s3, demo_offers, capsys):
    generate_emails.main()
    parse_inbox.main()

    products, rejects = ingest(s3)
    assert rejects == []
    assert len(products) == 63
    assert sorted(key.split("/")[0] for key in s3.landed()) == ["email", "email_pdf"]
    for offer in (o for rows in demo_offers.values() for o in rows):
        product = products[f"{offer['supplier']}#{offer['item_number']}"]
        assert (product.source, product.name, product.brand or "", product.unit_cost_original,
                product.currency_original, product.weight_kg, product.moq) == (
            offer["source"], offer["name"], offer["brand"], float(offer["price"]),
            "GBP", float(offer["weight_kg"]), 50)
        original = s3.objects[product.original_file]
        assert re.match(r"originals/(email|email_pdf)/\d{4}-\d\d-\d\d/", product.original_file)
        if offer["source"] == "email":
            sheet = openpyxl.load_workbook(io.BytesIO(original)).active
            assert sheet.cell(product.original_row, 1).value == offer["item_number"]
            assert sheet.cell(product.original_row, 4).value == f"£{float(offer['price']):,.2f}"
        else:
            assert product.original_row == offer["original_row"]

    records = {record["subject"]: record for record in s3.records()}
    assert len(records) == 4
    assert records["Excel price list"]["read"] == [{"file": "pricelist.xlsx", "source": "email", "rows": 3}]
    assert records["PDF price list"]["read"] == [{"file": "pricelist.pdf", "source": "email_pdf", "rows": 60}]
    [corrupt] = records["Corrected price list"]["skipped"]
    assert corrupt["file"] == "pricelist_corrected.xlsx"
    assert corrupt["reason"].startswith("the Excel file can't be opened: BadZipFile")
    assert records["Visit our stand"]["skipped"] == [
        {"file": None, "reason": "news@trade-fair.example isn't a known supplier"}]
    output = capsys.readouterr().out
    assert "skipped pricelist_corrected.xlsx in 'Corrected price list'" in output
    assert "skipped email in 'Visit our stand': news@trade-fair.example isn't a known supplier" in output
    kept = [body for key, body in s3.objects.items() if key.endswith(".eml")]
    assert sorted(kept) == sorted(inbox)


def test_pdf_table_runs_over_several_pages_with_repeated_headings(demo_offers):
    content = generate_emails.make_pdf(generate_emails.load_offers("email_pdf"))
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        assert len(pdf.pages) >= 2
        assert all("Item no." in page.extract_text() for page in pdf.pages)
    products = price_lists.read_pdf(content)
    assert [p["original_row"] for p in products] == list(range(1, 61))
    assert [p["item_number"] for p in products] == [o["item_number"] for o in demo_offers["email_pdf"]]


def test_same_email_twice_is_not_uploaded_again(inbox, s3, demo_offers, capsys):
    generate_emails.main()
    generate_emails.main()
    assert len(inbox) == 8
    parse_inbox.main()
    first = dict(s3.objects)
    assert len(ingest(s3)[0]) == 63
    parse_inbox.main()
    assert s3.objects == first
    assert "0 new emails, 8 already handled" in capsys.readouterr().out

    demo_offers["email"][0]["price"] = "9.99"
    with open(f"{generate_emails.OFFERS_DIR}/email.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, normalize.COLUMNS)
        writer.writeheader()
        writer.writerows(demo_offers["email"])
    generate_emails.main()
    parse_inbox.main()
    assert "1 new emails, 11 already handled" in capsys.readouterr().out


def test_two_lists_from_one_supplier_keep_both_and_use_the_newest_price(inbox, s3):
    old = excel([["A-1", "Kettle", "", "£5.00", 1, 10], ["A-2", "Lamp", "", "£6.00", 1, 10]])
    new = excel([["A-1", "Kettle", "", "£4.00", 1, 10]])
    send(inbox,
         generate_emails.make_email(HARBOUR, "Old", "", attachment=("list.xlsx", old)),
         generate_emails.make_email(HARBOUR, "New", "", attachment=("list.xlsx", new)))
    parse_inbox.main()
    products, rejects = ingest(s3)
    assert {p.product_id: p.unit_cost_original for p in products.values()} == {
        "Harbour-Trading#A-1": 4.0, "Harbour-Trading#A-2": 6.0}
    assert [r.reason.split(" of ")[0] for r in rejects] == ["repeats the item in row 3"]
    assert {s3.objects[p.original_file] for p in products.values()} == {old, new}


def test_s3_failing_at_any_upload_stops_with_an_error_and_the_next_run_finishes(
        inbox, s3, demo_offers):
    generate_emails.main()
    parse_inbox.main()
    uploads = s3.puts
    assert uploads == 12
    for fail_at in range(1, uploads + 1):
        s3.__init__()
        s3.fail_at = fail_at
        with pytest.raises(SystemExit, match="S3 failed: .*S3 is down"):
            parse_inbox.main()
        parse_inbox.main()
        products, rejects = ingest(s3)
        assert (len(products), rejects, len(s3.records())) == (63, [], 4)


def test_mailpit_down_stops_both_steps_with_an_error_and_no_upload(s3, demo_offers, monkeypatch):
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
    monkeypatch.setattr(generate_emails, "SMTP_PORT", port)
    monkeypatch.setattr(parse_inbox, "MAILPIT_URL", f"http://127.0.0.1:{port}")
    with pytest.raises(SystemExit, match="could not send to the test inbox"):
        generate_emails.main()
    with pytest.raises(SystemExit, match="could not read the test inbox"):
        parse_inbox.main()
    assert s3.objects == {}


def test_bad_rows_are_rejected_with_a_reason(inbox, s3):
    good = ["Kettle", "", "£1,234.50", 1.5, 10]
    rows = [["A-1", *good], ["A-2", "Lamp", "", None, 1, 10], ["A-3", "Fan", "", "POA", 1, 10],
            ["A-4", "Desk", "", "12,50", 1, 10], ["A-5", "Chair", "", "$9.00", 1, 10], [None, *good],
            [], [7, "Sofa", "", 20, 2, 5], ["Prices valid for 30 days"]]
    send(inbox, generate_emails.make_email(HARBOUR, "List", "", attachment=("list.xlsx", excel(rows))))
    parse_inbox.main()
    products, rejects = ingest(s3)
    assert {p.product_id: (p.unit_cost_original, p.original_row) for p in products.values()} == {
        "Harbour-Trading#A-1": (1234.5, 3), "Harbour-Trading#7": (20.0, 10)}
    assert [(r.reason, r.row["original_row"]) for r in rejects] == [
        ("missing price", "4"), ("price is not a number: 'POA'", "5"),
        ("price is not a number: '12,50'", "6"), ("price is not a number: '$9.00'", "7"),
        ("missing item_number", "8"), ("missing price", "11")]


def scan_pdf():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("L", (200, 200), 200).save(buf, "PDF")
    return buf.getvalue()


@pytest.mark.parametrize("attachment, reason", [
    (None, "no price list is attached"),
    (("scan.PDF", scan_pdf()), "the PDF is a scan with no text, and is waiting for a scan reader"),
    (("list.pdf", b"%PDF-1.4 broken"), "the PDF can't be opened: "),
    (("list.xlsx", b""), "the Excel file can't be opened: "),
    (("list.xlsx", excel([])), "no products found under the headings Item no., "),
    (("photo.jpg", b"jpeg"), "not an Excel (.xlsx) or PDF file"),
])
def test_unusable_email_is_recorded_and_the_next_one_still_works(inbox, s3, attachment, reason):
    good = excel([["A-1", "Kettle", "", "£5.00", 1, 10]])
    send(inbox,
         generate_emails.make_email(HARBOUR, "Good", "", attachment=("list.xlsx", good)),
         generate_emails.make_email(CASTLE, "Bad", "Hello", attachment=attachment))
    parse_inbox.main()
    assert list(ingest(s3)[0]) == ["Harbour-Trading#A-1"]
    [bad] = [record for record in s3.records() if record["subject"] == "Bad"]
    assert bad["read"] == []
    assert bad["skipped"][0]["reason"].startswith(reason)


def test_good_attachment_is_read_from_an_email_that_also_has_a_corrupt_one(inbox, s3):
    email = generate_emails.make_email(HARBOUR, "Two files", "", attachment=("bad.xlsx", b"broken"))
    good = excel([["A-1", "Kettle", "", "£5.00", 1, 10]])
    email.add_attachment(good, maintype="application", subtype="octet-stream", filename="good.xlsx")
    send(inbox, email)
    parse_inbox.main()
    [record] = s3.records()
    assert list(ingest(s3)[0]) == ["Harbour-Trading#A-1"]
    assert record["read"] == [{"file": "good.xlsx", "source": "email", "rows": 1}]
    assert [skip["file"] for skip in record["skipped"]] == ["bad.xlsx"]


def test_every_page_of_the_inbox_is_read(inbox, s3, monkeypatch):
    monkeypatch.setattr(parse_inbox, "PAGE_SIZE", 2)
    for n in range(5):
        content = excel([[f"A-{n}", "Kettle", "", "£5.00", 1, 10]])
        send(inbox, generate_emails.make_email(HARBOUR, f"List {n}", "", attachment=("list.xlsx", content)))
    parse_inbox.main()
    assert len(ingest(s3)[0]) == 5
