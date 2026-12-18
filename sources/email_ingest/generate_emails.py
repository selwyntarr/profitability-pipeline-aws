"""Writes the demo suppliers' emails and sends them to Mailpit over SMTP.

Three carry price lists made from data/offers/, one of them a scan. One has a
corrupt attachment and one isn't from a supplier, to show that both are skipped.
An email the inbox already has isn't sent again.
"""

import csv
import hashlib
import io
import os
import smtplib
import sys
from email.message import EmailMessage
from email.utils import formataddr, formatdate
from xml.sax.saxutils import escape

import openpyxl
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate

import parse_inbox
from price_lists import HEADINGS
import make_scans

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OFFERS_DIR = os.path.join(ROOT, "data", "offers")
SMTP_HOST, SMTP_PORT = "localhost", 1025
NAMES = {
    "sales@harbour-trading.example": "Harbour Trading Sales",
    "sales@castle-supplies.example": "Castle Supplies Trade Desk",
    "sales@oldbridge-stores.example": "Oldbridge Stores Wholesale",
    "news@trade-fair.example": "Trade Fair News",
}
EXCEL_TEXT = """Hello,

Please find our current trade price list attached as a spreadsheet. Prices are per
unit in pounds, and the minimum order for each item is in the last column.

Tell us which items you'd like and how many, and we'll confirm a delivery date.

Kind regards,
Harbour Trading Sales
"""
CORRECTED_TEXT = """Hello again,

We found a few mistakes in the list we sent earlier, so here is a corrected copy.
Please use this one for any new orders. Sorry for the trouble.

Kind regards,
Harbour Trading Sales
"""
PDF_TEXT = """Good morning,

Our latest trade price list is attached as a PDF. It runs over several pages, with
the same columns on each one. All prices are in pounds and don't include delivery.

If you need a price for a larger order, reply to this email and we'll work one out.

Best wishes,
Castle Supplies Trade Desk
"""
SCAN_TEXT = """Hi,

Here is our price list. We only keep it on paper, so this is a scan and one or two
prices may be hard to make out. Check with us if anything looks wrong.

Pack price is the unit price times the pack size.

Many thanks,
Oldbridge Stores Wholesale
"""
FAIR_TEXT = """Hello,

The trade fair opens next month, with more than two hundred stands to visit. Come
and see us by the main entrance for a floor plan and a list of talks.

We look forward to meeting you,
Trade Fair News
"""


def load_offers(source: str) -> list[dict]:
    path = os.path.join(OFFERS_DIR, f"{source}.csv")
    try:
        with open(path, newline="", encoding="utf-8") as f:
            offers = list(csv.DictReader(f))
    except FileNotFoundError:
        sys.exit(f"ERROR: {path} not found; run make seed")
    return [{**offer, "price": f"£{float(offer['price']):,.2f}"} for offer in offers]


def make_excel(offers: list[dict]) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Price list"
    sheet.append(["Harbour Trading - trade price list, GBP"])
    sheet.append(list(HEADINGS.values()))
    for offer in offers:
        sheet.append([offer["item_number"], offer["name"], offer["brand"], offer["price"],
                      float(offer["weight_kg"]), int(offer["order_size"])])
    buf = io.BytesIO()
    workbook.save(buf)
    return buf.getvalue()


def make_pdf(offers: list[dict]) -> bytes:
    styles = getSampleStyleSheet()
    rows = [list(HEADINGS.values())]
    for offer in offers:
        name = Paragraph(escape(offer["name"]), styles["BodyText"])
        rows.append([name if column == "name" else offer[column] for column in HEADINGS])
    grid = [("GRID", (0, 0), (-1, -1), 0.5, colors.grey)]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, title="Price list").build([
        Paragraph("Castle Supplies - trade price list, GBP", styles["Title"]),
        LongTable(rows, colWidths=[60, 190, 70, 60, 55, 75], repeatRows=1, style=grid),
    ])
    return buf.getvalue()


def make_email(sender: str, subject: str, text: str, version: str = "",
               attachment: tuple[str, bytes] | None = None) -> EmailMessage:
    """Build an email whose Message-ID only changes when the price list in it does."""
    digest = hashlib.sha256(f"{sender}\n{subject}\n{version}".encode()).hexdigest()[:24]
    msg = EmailMessage()
    msg["From"] = formataddr((NAMES[sender], sender))
    msg["To"] = "purchasing@shop.example"
    msg["Subject"] = subject
    msg["Date"] = formatdate()
    msg["Message-ID"] = f"<{digest}@{sender.split('@')[1]}>"
    msg.set_content(text)
    if attachment:
        name, content = attachment
        msg.add_attachment(content, maintype="application", subtype="octet-stream", filename=name)
    return msg


def make_emails() -> list[EmailMessage]:
    excel_offers, pdf_offers, scan_offers = map(load_offers, ("email", "email_pdf", "email_scan"))
    excel = make_excel(excel_offers)
    with open(make_scans.make()[0], "rb") as f:
        scan = f.read()
    harbour, castle, oldbridge, fair = NAMES
    return [
        make_email(harbour, "Corrected price list", CORRECTED_TEXT,
                   attachment=("pricelist_corrected.xlsx", excel[: len(excel) // 2])),
        make_email(fair, "Visit our stand", FAIR_TEXT),
        make_email(harbour, "Excel price list", EXCEL_TEXT, str(excel_offers), ("pricelist.xlsx", excel)),
        make_email(castle, "PDF price list", PDF_TEXT, str(pdf_offers),
                   ("pricelist.pdf", make_pdf(pdf_offers))),
        make_email(oldbridge, "Scanned price list", SCAN_TEXT, str(scan_offers),
                   ("pricelist_scan.pdf", scan)),
    ]


def main() -> None:
    made = make_emails()
    try:
        received = {f"<{message['MessageID']}>" for message in parse_inbox.inbox_messages()}
        emails = [msg for msg in made if msg["Message-ID"] not in received]
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as smtp:
            for msg in emails:
                smtp.send_message(msg)
    except OSError as exc:
        sys.exit(f"ERROR: could not send to the test inbox at {SMTP_HOST}:{SMTP_PORT}: {exc}\n"
                 "Start Mailpit with `make up` and run this again.")
    print(f"sent {len(emails)} emails to the test inbox, which already had {len(made) - len(emails)}")


if __name__ == "__main__":
    main()
