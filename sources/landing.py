"""Lands a supplier's original files and offers in S3."""

import csv
import io
import os
from datetime import datetime, timezone

import boto3

from pipeline_shared.normalize import COLUMNS

BUCKET = os.environ.get("RAW_BUCKET", "raw-supplier-data")
ENDPOINT = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")


def land(source: str, originals: dict[str, bytes], rows: list[dict]) -> str:
    """Store the originals, then the shared CSV, which is what starts ingest.

    Each row's original_file names one of the originals and is replaced by its S3 key.
    """
    now = datetime.now(timezone.utc)
    prefix = f"originals/{source}/{now:%Y-%m-%d}/{now:%H%M%S}_"
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows({**row, "original_file": prefix + row["original_file"]} for row in rows)

    s3 = boto3.client("s3", endpoint_url=ENDPOINT)
    for name, content in originals.items():
        s3.put_object(Bucket=BUCKET, Key=prefix + name, Body=content)
    key = f"{source}/{now:%Y-%m-%d}/offers_{now:%H%M%S}.csv"
    s3.put_object(Bucket=BUCKET, Key=key, Body=buf.getvalue().encode("utf-8"))
    return f"s3://{BUCKET}/{key}"
