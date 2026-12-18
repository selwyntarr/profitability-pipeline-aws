"""Writes the demo suppliers' emails and sends them to Mailpit over SMTP.

Two carry price lists made from data/offers/. One has a corrupt attachment and
one isn't from a supplier, to show that both are skipped.
"""

import csv
import hashlib
import io
import os
import smtplib
import sys
from email.message import EmailMessage
from email.utils import formatdate
from xml.sax.saxutils import escape

import openpyxl
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate

from price_lists import HEADINGS

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OFFERS_DIR = os.path.join(ROOT, "data", "offers")
SMTP_HOST, SMTP_PORT = "localhost", 1025
TEXT = "Hello,\n\nOur current trade prices are attached.\n\nKind regards\n"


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
    msg["From"] = sender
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
    excel_offers, pdf_offers = load_offers("email"), load_offers("email_pdf")
    excel = make_excel(excel_offers)
    harbour, castle = "sales@harbour-trading.example", "sales@castle-supplies.example"
    return [
        make_email(harbour, "Corrected price list", TEXT,
                   attachment=("pricelist_corrected.xlsx", excel[: len(excel) // 2])),
        make_email("news@trade-fair.example", "Visit our stand", "Hello,\n\nCome and see us.\n"),
        make_email(harbour, "Excel price list", TEXT, str(excel_offers), ("pricelist.xlsx", excel)),
        make_email(castle, "PDF price list", TEXT, str(pdf_offers),
                   ("pricelist.pdf", make_pdf(pdf_offers))),
    ]


def main() -> None:
    emails = make_emails()
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as smtp:
            for msg in emails:
                smtp.send_message(msg)
    except OSError as exc:
        sys.exit(f"ERROR: could not send to the test inbox at {SMTP_HOST}:{SMTP_PORT}: {exc}\n"
                 "Start Mailpit with `make up` and run this again.")
    print(f"sent {len(emails)} emails to the test inbox")


if __name__ == "__main__":
    main()
