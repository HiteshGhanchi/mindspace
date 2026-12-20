"""SQS client (ElasticMQ locally, SQS in the cloud)."""
from __future__ import annotations

import json
from functools import lru_cache

import boto3

from .settings import settings


@lru_cache(maxsize=1)
def client():
    s = settings()
    if s.sqs_endpoint:                                   # ElasticMQ
        return boto3.client("sqs", endpoint_url=s.sqs_endpoint, region_name="us-east-1",
                            aws_access_key_id="x", aws_secret_access_key="x")
    return boto3.client("sqs", region_name=s.aws_region)   # real SQS


@lru_cache(maxsize=8)
def url(name: str) -> str:
    return client().get_queue_url(QueueName=name)["QueueUrl"]


def send_batch(name: str, bodies: list[dict]) -> None:
    for i in range(0, len(bodies), 10):
        part = bodies[i:i + 10]
        client().send_message_batch(QueueUrl=url(name), Entries=[
            {"Id": str(j), "MessageBody": json.dumps(b)} for j, b in enumerate(part)])


def receive(name: str, n: int = 10, wait: int = 1) -> list[dict]:
    r = client().receive_message(QueueUrl=url(name), MaxNumberOfMessages=n, WaitTimeSeconds=wait)
    return [{"receipt": m["ReceiptHandle"], "body": json.loads(m["Body"])} for m in r.get("Messages", [])]


def delete(name: str, receipt: str) -> None:
    client().delete_message(QueueUrl=url(name), ReceiptHandle=receipt)


def purge(name: str) -> None:
    client().purge_queue(QueueUrl=url(name))
