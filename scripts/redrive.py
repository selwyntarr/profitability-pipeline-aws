"""Replay dead-lettered Lambda events (make redrive).

Async Lambda failures land the original invoke payload in the function's DLQ.
Stream failures land only the batch's position, so its records are read from
the stream again. This re-invokes the owning Lambda and deletes the message on
success.
"""

import json
import os

import boto3
from botocore.exceptions import ClientError

ENDPOINT = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")
AWS = {"endpoint_url": ENDPOINT, "region_name": os.environ.get("AWS_DEFAULT_REGION", "eu-west-2")}
QUEUES = {"ingest-dlq": "ingest", "profitability-dlq": "profitability"}

sqs = boto3.client("sqs", **AWS)
lam = boto3.client("lambda", **AWS)
streams = boto3.client("dynamodbstreams", **AWS)


def stream_records(batch: dict) -> list[dict]:
    """Read a failed batch's records from its stream, or raise ValueError if any are gone."""
    iterator = streams.get_shard_iterator(
        StreamArn=batch["streamArn"], ShardId=batch["shardId"],
        ShardIteratorType="AT_SEQUENCE_NUMBER", SequenceNumber=batch["startSequenceNumber"],
    )["ShardIterator"]
    end, records = int(batch["endSequenceNumber"]), []
    while iterator:
        page = streams.get_records(ShardIterator=iterator)
        for record in page["Records"]:
            if int(record["dynamodb"]["SequenceNumber"]) <= end:
                records.append({"eventName": record["eventName"],
                                "dynamodb": {"Keys": record["dynamodb"]["Keys"]}})
            if int(record["dynamodb"]["SequenceNumber"]) >= end:
                return records
        iterator = page.get("NextShardIterator") if page["Records"] else None
    raise ValueError("the stream no longer has all of this batch")


def left() -> dict[str, int]:
    """Count the messages in each queue, including those hidden after a failed try."""
    names = ["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"]
    counts = {}
    for queue in QUEUES:
        url = sqs.get_queue_url(QueueName=queue)["QueueUrl"]
        attributes = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=names)["Attributes"]
        counts[queue] = sum(int(attributes[name]) for name in names)
    return counts


def main() -> None:
    replayed = 0
    for queue, function in QUEUES.items():
        try:
            url = sqs.get_queue_url(QueueName=queue)["QueueUrl"]
        except sqs.exceptions.QueueDoesNotExist:
            continue
        while True:
            msgs = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10,
                                       WaitTimeSeconds=1).get("Messages", [])
            if not msgs:
                break
            for msg in msgs:
                payload = msg["Body"]
                try:  # DLQ body may wrap the event in SNS/asyncInvoke envelopes
                    body = json.loads(payload)
                    payload = json.dumps(body.get("requestPayload", body))
                except (ValueError, AttributeError):
                    body = {}
                if "DDBStreamBatchInfo" in body:
                    try:
                        payload = json.dumps({"Records": stream_records(body["DDBStreamBatchInfo"])})
                    except (ClientError, ValueError) as exc:
                        print(f"{queue}: can't replay a batch, leaving message in queue: {exc}")
                        continue
                resp = lam.invoke(FunctionName=function, Payload=payload.encode())
                if resp.get("FunctionError"):
                    print(f"{queue}: replay FAILED again, leaving message in queue")
                    continue
                sqs.delete_message(QueueUrl=url, ReceiptHandle=msg["ReceiptHandle"])
                replayed += 1
                print(f"{queue}: replayed 1 event -> {function}")
    waiting = {queue: count for queue, count in left().items() if count}
    print(f"{replayed} events replayed, {sum(waiting.values())} left in the queues")
    for queue, count in waiting.items():
        print(f"  {queue}: {count}. A message that failed again is hidden for 30 seconds before it can be replayed")


if __name__ == "__main__":
    main()
