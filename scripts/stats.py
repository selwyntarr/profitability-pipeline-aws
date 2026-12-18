"""Pipeline throughput stats from the `runs` table (make stats)."""

import os
from collections import defaultdict
from datetime import datetime

import boto3

ENDPOINT = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")
ddb = boto3.resource("dynamodb", endpoint_url=ENDPOINT)


def main() -> None:
    table = ddb.Table(os.environ.get("RUNS_TABLE", "runs"))
    items, kwargs = [], {}
    while True:
        page = table.scan(**kwargs)
        items.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    if not items:
        print("no runs recorded yet — fire the sources first (make run-sources)")
        return

    by_source = defaultdict(list)
    for it in items:
        by_source[it["source"]].append(it)

    print(f"{'source':<10} {'files':>6} {'rows':>9} {'accepted':>9} {'rejected':>9} {'rows/s':>8}  last run")
    total_rows = 0
    for source, runs in sorted(by_source.items()):
        rows = sum(int(r["rows_in"]) for r in runs)
        acc = sum(int(r["accepted"]) for r in runs)
        rej = sum(int(r["rejected"]) for r in runs)
        times = sorted(datetime.fromisoformat(r["finished_at"]) for r in runs)
        span = max((times[-1] - times[0]).total_seconds(), 1.0)
        total_rows += rows
        print(f"{source:<10} {len(runs):>6} {rows:>9} {acc:>9} {rej:>9} "
              f"{rows / span:>8.0f}  {times[-1].isoformat()}")
    print(f"\ntotal rows processed: {total_rows} across {len(items)} ingest invocations")


if __name__ == "__main__":
    main()
