"""Simulates the supplier email channel: wraps the prepared price-list CSVs
(data/feeds/email/*.csv) into real RFC-822 .eml messages with CSV
attachments, dropped into inbox/ — as if fetched from a mailbox."""

import argparse
import os
from datetime import datetime, timezone
from email.message import EmailMessage

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FEED_DIR = os.path.join(ROOT, "data", "feeds", "email")
INBOX = os.path.join(ROOT, "inbox")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", default=os.environ.get("SCALE", "demo"))
    ap.parse_args()

    os.makedirs(INBOX, exist_ok=True)
    for old in os.listdir(INBOX):
        os.remove(os.path.join(INBOX, old))

    count = 0
    for name in sorted(os.listdir(FEED_DIR)):
        if not name.endswith(".csv"):
            continue
        msg = EmailMessage()
        msg["From"] = "Shenzhen Huaqiang Trading <sales@szh-trading.example.cn>"
        msg["To"] = "purchasing@yourcompany.example.co.uk"
        msg["Subject"] = f"Updated price list {name} - best FOB offer"
        msg["Date"] = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
        msg.set_content(
            "Dear partner,\n\nPlease find attached our updated price list. "
            "Prices valid 30 days, FOB Shenzhen.\n\nBest regards,\nMs. Chen\n"
        )
        with open(os.path.join(FEED_DIR, name), "rb") as f:
            msg.add_attachment(
                f.read(), maintype="text", subtype="csv", filename=name
            )
        out = os.path.join(INBOX, name.replace(".csv", ".eml"))
        with open(out, "wb") as f:
            f.write(bytes(msg))
        count += 1
    print(f"generated {count} supplier emails -> {INBOX}/")


if __name__ == "__main__":
    main()
