"""Replay dead-lettered Lambda events (make redrive).

Async Lambda failures land the original invoke payload in the function's
DLQ; this re-invokes the owning Lambda with that payload and deletes the
message on success.
"""

import json
import os

import boto3

ENDPOINT = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")
QUEUES = {"ingest-dlq": "ingest", "profitability-dlq": "profitability"}

sqs = boto3.client("sqs", endpoint_url=ENDPOINT)
lam = boto3.client("lambda", endpoint_url=ENDPOINT)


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
                    pass
                resp = lam.invoke(FunctionName=function, Payload=payload.encode())
                if resp.get("FunctionError"):
                    print(f"{queue}: replay FAILED again, leaving message in queue")
                    continue
                sqs.delete_message(QueueUrl=url, ReceiptHandle=msg["ReceiptHandle"])
                replayed += 1
                print(f"{queue}: replayed 1 event -> {function}")
    print(f"redrive complete: {replayed} events replayed")


if __name__ == "__main__":
    main()
