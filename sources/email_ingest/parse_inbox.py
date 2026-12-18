"""Fetches supplier emails from Mailpit and lands their price lists in S3.

Every email is kept under originals/emails/ with a record of what was read or
skipped. The record is written last, so a run that stops half-way is repeated.
"""

import hashlib
import json
import os
import re
import sys
from email import message_from_bytes, policy

import boto3
import requests
from botocore.exceptions import BotoCoreError, ClientError

sys.path.insert(0, SOURCES := os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(SOURCES), "shared"))
import landing
from price_lists import read_excel, read_pdf

MAILPIT_URL = "http://localhost:8025"
PAGE_SIZE = 100
EMAILS = "originals/emails/"
SUPPLIERS = {
    "sales@harbour-trading.example": ("Harbour-Trading", "GBP"),
    "sales@castle-supplies.example": ("Castle-Supplies", "GBP"),
}
READERS = {".xlsx": ("email", read_excel), ".pdf": ("email_pdf", read_pdf)}


def _get(path: str, **params) -> requests.Response:
    resp = requests.get(MAILPIT_URL + path, params=params, timeout=30)
    resp.raise_for_status()
    return resp


def fetch_new(handled: set[str]) -> list[dict]:
    """Return the emails that have no record yet, newest first."""
    emails, seen, start = [], set(handled), 0
    while page := _get("/api/v1/messages", start=start, limit=PAGE_SIZE).json()["messages"]:
        start += len(page)
        for message in page:
            key = hashlib.sha256(message["MessageID"].encode()).hexdigest()[:16]
            if key in seen:
                continue
            seen.add(key)
            emails.append({
                "key": key,
                "message_id": message["MessageID"],
                "from": message["From"]["Address"].lower(),
                "subject": message["Subject"],
                "raw": _get(f"/api/v1/message/{message['ID']}/raw").content,
            })
    print(f"{len(emails)} new emails, {start - len(emails)} already handled")
    return emails


def read_attachment(name: str, content: bytes, sender: str) -> tuple[str, list[dict]]:
    """Return the source and rows of one price list, or raise ValueError with a reason."""
    extension = os.path.splitext(name)[1].lower()
    if extension not in READERS:
        raise ValueError("not an Excel (.xlsx) or PDF file")
    source, read = READERS[extension]
    supplier, currency = SUPPLIERS[sender]
    return source, [{
        **product, "supplier": supplier, "source": source, "currency": currency,
        "needs_review": "false",
    } for product in read(content)]


def read_email(email: dict) -> tuple[list[dict], list[dict]]:
    """Return the price lists read from an email, and what was skipped with a reason."""
    if email["from"] not in SUPPLIERS:
        return [], [{"file": None, "reason": f"{email['from'] or 'the sender'} isn't a known supplier"}]
    message = message_from_bytes(email["raw"], policy=policy.default)
    parts = [part for part in message.walk() if part.get_filename() and not part.is_multipart()]
    if not parts:
        return [], [{"file": None, "reason": "no price list is attached"}]
    lists, skipped = [], []
    for number, part in enumerate(parts, 1):
        name = re.split(r"[\\/]", part.get_filename())[-1]
        content = part.get_payload(decode=True)
        try:
            source, rows = read_attachment(name, content, email["from"])
        except ValueError as exc:
            skipped.append({"file": name, "reason": str(exc)})
            continue
        original = f"{email['key']}/{number}/{name}"
        lists.append({"file": name, "source": source, "original": original, "content": content,
                      "rows": [{**row, "original_file": original} for row in rows]})
    return lists, skipped


def handled_emails(s3) -> set[str]:
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=landing.BUCKET, Prefix=EMAILS)
    keys = [item["Key"] for page in pages for item in page.get("Contents", [])]
    return {key.removeprefix(EMAILS).removesuffix(".json") for key in keys if key.endswith(".json")}


def run() -> None:
    s3 = boto3.client("s3", endpoint_url=landing.ENDPOINT)
    emails = fetch_new(handled_emails(s3))
    by_source, records = {}, {}
    for email in emails:
        lists, skipped = read_email(email)
        for price_list in lists:
            by_source.setdefault(price_list["source"], []).append(price_list)
        read = [{"file": p["file"], "source": p["source"], "rows": len(p["rows"])} for p in lists]
        records[email["key"]] = {
            **{field: email[field] for field in ("message_id", "from", "subject")},
            "read": read, "skipped": skipped,
        }

    for email in emails:
        s3.put_object(Bucket=landing.BUCKET, Key=f"{EMAILS}{email['key']}.eml", Body=email["raw"])
    for source, lists in by_source.items():
        rows = [row for price_list in lists for row in price_list["rows"]]
        originals = {price_list["original"]: price_list["content"] for price_list in lists}
        print(f"read {len(rows)} rows -> {landing.land(source, originals, rows)}")
    for key, record in records.items():
        s3.put_object(Bucket=landing.BUCKET, Key=f"{EMAILS}{key}.json",
                      Body=json.dumps(record, indent=2).encode())
        for skip in record["skipped"]:
            print(f"skipped {skip['file'] or 'email'} in {record['subject']!r}: {skip['reason']}")


def main() -> None:
    try:
        run()
    except requests.RequestException as exc:
        sys.exit(f"ERROR: could not read the test inbox: {exc}\n"
                 "Nothing was uploaded. Start Mailpit with `make up` and run this again.")
    except (BotoCoreError, ClientError) as exc:
        sys.exit(f"ERROR: S3 failed: {exc}\nRun this again to finish the emails that have no record.")


if __name__ == "__main__":
    main()
