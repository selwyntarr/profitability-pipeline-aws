import json

import boto3
import pytest
from botocore.exceptions import ClientError

from test_missing_feeds import load

BATCH = {"DDBStreamBatchInfo": {
    "streamArn": "arn", "shardId": "shard", "startSequenceNumber": "9", "endSequenceNumber": "11"}}
EVENT = {"Records": [{"s3": "upload"}]}


def record(number):
    return {"eventName": "MODIFY", "dynamodb": {
        "Keys": {"product_id": {"S": f"Acme#{number}"}}, "SequenceNumber": str(number),
        "ApproximateCreationDateTime": object()}}


class FakeAws:
    """SQS, Lambda and DynamoDB Streams, with one message waiting in the profitability queue."""

    def __init__(self, message):
        self.messages, self.invoked, self.error = [message], [], None
        self.pages = [[record(9), record(10)], [record(11), record(12)]]
        self.exceptions = type("E", (), {"QueueDoesNotExist": KeyError})

    def get_queue_url(self, QueueName):
        return {"QueueUrl": QueueName}

    def get_queue_attributes(self, QueueUrl, AttributeNames):
        left = len(self.messages) if QueueUrl == "profitability-dlq" else 0
        return {"Attributes": dict(zip(AttributeNames, ("0", str(left)), strict=True))}

    def receive_message(self, QueueUrl, **kwargs):
        waiting, self.unseen = getattr(self, "unseen", self.messages), []
        if QueueUrl != "profitability-dlq":
            self.unseen = waiting
            return {}
        return {"Messages": [{"Body": json.dumps(m), "ReceiptHandle": m} for m in waiting]}

    def delete_message(self, QueueUrl, ReceiptHandle):
        self.messages.remove(ReceiptHandle)

    def invoke(self, FunctionName, Payload):
        self.invoked.append((FunctionName, json.loads(Payload)))
        return {"FunctionError": self.error} if self.error else {}

    def get_shard_iterator(self, SequenceNumber, **kwargs):
        if self.pages is None:
            raise ClientError({"Error": {"Code": "TrimmedDataAccessException"}}, "GetShardIterator")
        assert SequenceNumber == "9"
        return {"ShardIterator": "0"}

    def get_records(self, ShardIterator):
        number = int(ShardIterator)
        page = self.pages[number] if number < len(self.pages) else []
        return {"Records": page, "NextShardIterator": str(number + 1)}


def redrive(monkeypatch, message, **state):
    aws = FakeAws(message)
    vars(aws).update(state)
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: aws)
    load("scripts/redrive").main()
    return aws


def test_a_failed_stream_batch_is_read_again_and_replayed(monkeypatch, capsys):
    aws = redrive(monkeypatch, BATCH)
    assert "1 events replayed, 0 left in the queues" in capsys.readouterr().out
    [(function, event)] = aws.invoked
    assert function == "profitability"
    assert [r["dynamodb"]["Keys"]["product_id"]["S"] for r in event["Records"]] == [
        "Acme#9", "Acme#10", "Acme#11"]
    assert aws.messages == []


@pytest.mark.parametrize("message", [EVENT, {"requestPayload": EVENT}])
def test_a_failed_upload_event_is_replayed_as_it_was(monkeypatch, message):
    aws = redrive(monkeypatch, message)
    assert aws.invoked == [("profitability", EVENT)]
    assert aws.messages == []


@pytest.mark.parametrize("state", [{"pages": None}, {"pages": [[record(9)]]}, {"error": "Unhandled"}])
def test_a_batch_that_cannot_be_replayed_stays_in_the_queue_and_is_counted(monkeypatch, capsys, state):
    aws = redrive(monkeypatch, BATCH, **state)
    printed = capsys.readouterr().out
    assert "0 events replayed, 1 left in the queues" in printed
    assert "profitability-dlq: 1." in printed
    assert aws.messages == [BATCH]
    assert len(aws.invoked) == ("error" in state)
