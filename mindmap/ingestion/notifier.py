"""Notification shim: stands in for S3 ObjectCreated -> SQS.

MinIO cannot publish to SQS, so this polls the bucket and enqueues one message per new or
re-written object. Re-writing the same key (a client retry) changes LastModified and produces a
second message, exactly like a real S3 event would. The writer must therefore be idempotent.
"""
from __future__ import annotations

from mindmap.common import kv, queue, s3
from mindmap.common.settings import settings

SEEN = "notified:telemetry"
SEEN_PHOTOS = "notified:photos"


def poll(kind: str = "chunks") -> int:
    """kind: 'chunks' (telemetry bucket -> chunk-queue) or 'photos' (photos bucket -> photo-queue)."""
    cfg = settings()
    bucket, queue_name, seen_key = ((cfg.s3_bucket_telemetry, cfg.sqs_chunk_queue, SEEN) if kind == "chunks"
                                    else (cfg.s3_bucket_photos, cfg.sqs_photo_queue, SEEN_PHOTOS))
    seen = kv.get_all(seen_key)
    msgs, marks = [], {}
    for o in s3.list_objects(bucket=bucket):
        mark = f"{o['LastModified'].isoformat()}|{o['ETag']}"
        if seen.get(o["Key"]) != mark:
            msgs.append({"bucket": bucket, "key": o["Key"]})
            marks[o["Key"]] = mark
    if msgs:
        queue.send_batch(queue_name, msgs)
        kv.set_many(seen_key, marks)
    return len(msgs)
