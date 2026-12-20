"""Event writer = queue worker. Production: a KEDA-scaled deployment pulling from SQS.

For each message: fetch chunk from S3, validate, then in ONE transaction insert the
telemetry_chunk row and its events. Idempotent twice over:
  * (attempt_id, chunk_no) primary key: a re-delivered or re-uploaded chunk is skipped whole
  * event_id primary key / (attempt_id, seq_no) unique: overlapping events are skipped one by one
Failures are not deleted from the queue; after 3 receives ElasticMQ/SQS moves them to chunk-dlq.
"""
from __future__ import annotations

from psycopg.types.json import Jsonb

from mindmap.common import db, queue, s3
from mindmap.common.logging import get_logger
from mindmap.common.settings import settings
from mindmap.ingestion.models import Chunk, decode

log = get_logger("event_writer")

INSERT_EVENT = """INSERT INTO attempt_event
    (event_id, attempt_id, chunk_no, seq_no, client_ts, mono_ms, type, question_id, payload)
    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING"""


def ingest_chunk(con, chunk: Chunk, key: str) -> dict:
    """Pure DB step (unit-testable). Returns {'status': 'ok'|'duplicate_chunk', 'inserted': n}."""
    with con.transaction():
        row = con.execute("SELECT tenant_id, test_id FROM attempt WHERE attempt_id=%s",
                          (chunk.attempt_id,)).fetchone()
        if row is None:
            raise ValueError(f"unknown attempt {chunk.attempt_id}")
        if row != (chunk.tenant_id, chunk.test_id):
            raise ValueError("chunk tenant/test does not match the attempt")
        if key != chunk.key:
            raise ValueError(f"object key {key} does not match chunk contents")
        cur = con.execute(
            """INSERT INTO telemetry_chunk (attempt_id, chunk_no, seq_from, seq_to, n_events, s3_key)
               VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (attempt_id, chunk_no) DO NOTHING""",
            (chunk.attempt_id, chunk.chunk_no, chunk.seq_from, chunk.seq_to, len(chunk.events), key))
        if cur.rowcount == 0:
            return {"status": "duplicate_chunk", "inserted": 0}
        cur = con.cursor()                       # count rows THIS call inserted (a before/after count races with parallel workers)
        cur.executemany(INSERT_EVENT + " RETURNING 1", [
            (e.event_id, e.attempt_id, chunk.chunk_no, e.seq_no, e.client_ts, e.mono_ms, e.type,
             e.question_id, Jsonb(e.payload)) for e in chunk.events], returning=True)
        inserted = 0
        while True:
            inserted += cur.fetchone() is not None
            if not cur.nextset():
                break
        for e in chunk.events:
            if e.type == "attempt_started":
                con.execute("UPDATE attempt SET started_at=%s WHERE attempt_id=%s", (e.client_ts, e.attempt_id))
            elif e.type == "attempt_submitted":
                con.execute("UPDATE attempt SET submitted_at=%s, status='submitted' WHERE attempt_id=%s",
                            (e.client_ts, e.attempt_id))
    return {"status": "ok", "inserted": inserted}


def handle(con, body: dict) -> dict:
    chunk = Chunk.model_validate(decode(s3.get_bytes(body["key"], body["bucket"])))
    return ingest_chunk(con, chunk, body["key"])


def drain(max_idle_polls: int = 2, verbose: bool = False, workers: int = 1) -> dict:
    """Run the worker loop until the queue stays empty (production: loop forever, KEDA/Lambda scales the copies).
    workers > 1 runs that many loops in threads, each with its own connection (what concurrent Lambdas do)."""
    import threading
    stats = {"ok": 0, "duplicate_chunk": 0, "failed": 0, "events": 0}
    lock, name = threading.Lock(), settings().sqs_chunk_queue

    def loop():
        idle = 0
        with db.connect() as con:
            while idle < max_idle_polls:
                msgs = queue.receive(name, n=10, wait=1)
                idle = idle + 1 if not msgs else 0
                for m in msgs:
                    try:
                        res = handle(con, m["body"])
                        with lock:
                            stats[res["status"]] += 1
                            stats["events"] += res["inserted"]
                        if verbose:
                            log.info("%s %s inserted=%s", res["status"], m["body"]["key"], res["inserted"])
                        queue.delete(name, m["receipt"])
                    except Exception as exc:   # left on the queue -> retried -> DLQ after maxReceiveCount
                        with lock:
                            stats["failed"] += 1
                        log.error("failed %s: %s", m["body"].get("key"), exc)

    threads = [threading.Thread(target=loop) for _ in range(workers)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return stats
