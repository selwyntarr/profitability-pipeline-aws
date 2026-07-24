"""Parses the .eml inbox, extracts CSV attachments, and lands them in S3
under email/ — the mailbox side of the email source."""

import email
import email.policy
import os
from datetime import datetime, timezone

import boto3

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INBOX = os.path.join(ROOT, "inbox")
BUCKET = os.environ.get("RAW_BUCKET", "raw-supplier-data")
ENDPOINT = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")


def main() -> None:
    s3 = boto3.client("s3", endpoint_url=ENDPOINT)
    now = datetime.now(timezone.utc)
    uploaded = 0
    for name in sorted(os.listdir(INBOX)):
        if not name.endswith(".eml"):
            continue
        with open(os.path.join(INBOX, name), "rb") as f:
            msg = email.message_from_binary_file(f, policy=email.policy.default)
        for part in msg.iter_attachments():
            fname = part.get_filename() or "attachment.csv"
            if not fname.endswith(".csv"):
                continue
            key = f"email/{now:%Y-%m-%d}/{now:%H%M%S}_{fname}"
            s3.put_object(Bucket=BUCKET, Key=key, Body=part.get_payload(decode=True))
            uploaded += 1
            print(f"extracted {fname} from {name} -> s3://{BUCKET}/{key}")
    print(f"uploaded {uploaded} attachments")


if __name__ == "__main__":
    main()
