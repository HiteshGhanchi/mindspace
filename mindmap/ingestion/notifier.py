"""Notification shim: stands in for S3 ObjectCreated -> SQS.

MinIO cannot publish to SQS, so this polls the bucket and enqueues one message per new or
re-written object. Re-writing the same key (a client retry) changes LastModified and produces a
second message, exactly like a real S3 event would. The writer must therefore be idempotent.
"""
from __future__ import annotations

from mindmap.common import queue, redis, s3
from mindmap.common.settings import settings

SEEN = "notified:telemetry"


def poll() -> int:
    r, seen = redis.client(), None
    seen = r.hgetall(SEEN)
    msgs, marks = [], {}
    for o in s3.list_objects():
        mark = f"{o['LastModified'].isoformat()}|{o['ETag']}"
        if seen.get(o["Key"]) != mark:
            msgs.append({"bucket": settings().s3_bucket_telemetry, "key": o["Key"]})
            marks[o["Key"]] = mark
    if msgs:
        queue.send_batch(settings().sqs_chunk_queue, msgs)
        r.hset(SEEN, mapping=marks)
    return len(msgs)
