"""Clear a running demo (demo.py clear), or wait until every product is scored (demo.py wait).

Both refuse to run unless the endpoint is this project's own LocalStack.
"""

import os
import subprocess
import sys
import time
from collections import Counter
from urllib.parse import urlsplit

import requests

sys.path.insert(0, ROOT := os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import redrive
from dashboard.api import main as dashboard

MAILPIT_URL = "http://localhost:8025"
CATALOGUE = os.path.join(ROOT, "data", "shop_catalogue.csv")
CATALOGUE_KEY = "catalogue/shop_catalogue.csv"
NOT_LISTS = ("originals/", "rejected/", "catalogue/")
READING_S, TIMEOUT_S = 30, 180


def check_local() -> None:
    """Stop unless the endpoints are on this computer and belong to this project's containers."""
    for name in ("LOCALSTACK_URL", "AWS_ENDPOINT_URL"):
        url = os.environ.get(name) or redrive.ENDPOINT
        if urlsplit(url).hostname not in ("localhost", "127.0.0.1", "::1"):
            sys.exit(f"ERROR: {name} is {url}, which isn't on this computer. Nothing was changed.")
    for container, inside, url in (("profit-localstack", 4566, redrive.ENDPOINT),
                                   ("profit-mailpit", 8025, MAILPIT_URL)):
        ports = subprocess.run(["docker", "port", container, str(inside)], capture_output=True, text=True)
        if str(urlsplit(url).port) not in {line.rpartition(":")[2] for line in ports.stdout.splitlines()}:
            sys.exit(f"ERROR: {url} isn't this project's {container} container. Nothing was changed.\n"
                     "Start the demo with `make demo`.")


def stored_keys() -> list[str]:
    pages = dashboard.s3.get_paginator("list_objects_v2").paginate(Bucket=dashboard.BUCKET)
    return [item["Key"] for page in pages for item in page.get("Contents", [])]


def without_a_run(keys: list[str], runs: list[dict]) -> set[str]:
    """Return the supplier lists that ingest hasn't finished."""
    return {key for key in keys if not key.startswith(NOT_LISTS)} - {run["key"] for run in runs}


def delete_items(table: str, key: str, items: list[dict]) -> None:
    with dashboard.ddb.Table(table).batch_writer() as batch:
        for item in items:
            batch.delete_item(Key={key: item[key]})


def clear() -> None:
    """Delete what the pipeline stored, but not a list that arrives while this runs.

    The runs are read before the files, so a list is only deleted once ingest has finished it.
    """
    if not os.path.exists(CATALOGUE):
        sys.exit(f"ERROR: {CATALOGUE} not found; run make seed. Nothing was changed.")
    deadline = time.time() + READING_S
    while True:
        runs = dashboard._scan("runs")
        keys = stored_keys()
        unread = without_a_run(keys, runs)
        if not unread or time.time() > deadline:
            break
        time.sleep(1)
    if unread:
        print(f"Clearing {len(unread)} lists that ingest never finished.")
    stored = [{"Key": key} for key in keys if key != CATALOGUE_KEY]
    for start in range(0, len(stored), 1000):
        dashboard.s3.delete_objects(
            Bucket=dashboard.BUCKET, Delete={"Objects": stored[start:start + 1000]})
    dashboard.s3.upload_file(CATALOGUE, dashboard.BUCKET, CATALOGUE_KEY)
    delete_items("runs", "run_id", runs)
    for table in ("products", "decisions", "profitability"):
        delete_items(table, "product_id", dashboard._scan(table))
    for queue in redrive.QUEUES:
        redrive.sqs.purge_queue(QueueUrl=redrive.sqs.get_queue_url(QueueName=queue)["QueueUrl"])
    requests.delete(f"{MAILPIT_URL}/api/v1/messages", timeout=30).raise_for_status()
    print("Cleared the products, results, decisions, runs, files, queues and inbox.")


def unscored() -> int:
    """Count the products with no result since they last arrived, and drop results with no product."""
    arrived = {p["product_id"]: p["ingested_at"] for p in dashboard._scan("products")}
    results = {r["product_id"]: r for r in dashboard._scan("profitability")}
    delete_items("profitability", "product_id", [r for key, r in results.items() if key not in arrived])
    return sum(key not in results or results[key]["scored_at"] < at for key, at in arrived.items())


def wait() -> None:
    """Wait until every list is read and every product is scored, then print the totals."""
    deadline, shown_at = time.time() + TIMEOUT_S, 0.0
    while True:
        keys = stored_keys()
        left = len(without_a_run(keys, dashboard._scan("runs"))), unscored()
        if not any(left):
            break
        progress = f"{left[0]} lists to read and {left[1]} products to score"
        if time.time() > deadline:
            sys.exit(f"ERROR: the demo is NOT ready. After {TIMEOUT_S} seconds there are still {progress}.\n"
                     f"{sum(redrive.left().values())} failed messages are in the queues.")
        if time.time() - shown_at > 5:
            print(f"Waiting: {progress}", flush=True)
            shown_at = time.time()
        time.sleep(4)
    dashboard._cache.clear()
    totals = dashboard.overview()
    if not totals["sent"]:
        sys.exit("ERROR: the demo is NOT ready. No supplier has sent anything; run make run-sources.")
    ends = Counter()
    for step in totals["flow"]:
        ends[step["end"]] += step["count"]
    print(f"\n{totals['sent']} rows sent: {totals['accepted']} products and {totals['rejected']} rejected rows")
    for end, label in (("BUY", "BUY"), ("WATCH", "WATCH"), ("SKIP", "SKIP"), ("NO_DATA", "NO_DATA"),
                       ("WAITING", "waiting for a person"), ("NO_MATCH", "no match")):
        print(f"  {ends[end]:>5}  {label}")
    if any(key.endswith(".waiting.json") for key in keys):
        print("The scanned list is missing: install a scan reader, then run make run-source-email.")
    if failed := sum(redrive.left().values()):
        sys.exit(f"ERROR: {failed} failed messages are in the queues. Run make redrive.")
    print("The demo is ready. Open the dashboard with: make dashboard")


def main() -> None:
    step = {"clear": clear, "wait": wait}[sys.argv[1]]
    check_local()
    step()


if __name__ == "__main__":
    main()
