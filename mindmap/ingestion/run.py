"""Ingestion runner.

  python -m mindmap.ingestion.run demo   # narrated M3 demo (2 attempts, offline gap, duplicate chunk)
  python -m mindmap.ingestion.run all    # ingest every seeded attempt (personas via link API, class direct)
  python -m mindmap.ingestion.run reset  # wipe ingested telemetry (rows, objects, queue state)
"""
from __future__ import annotations

import gzip
import json
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from mindmap.common import db, queue, redis, s3
from mindmap.common.logging import get_logger
from mindmap.common.settings import settings
from mindmap.ingestion import event_writer, notifier, upload_api
from mindmap.ingestion.device import ApiUploader, Device, DirectUploader

get_logger("ingestion")  # configures logging (quiet HTTP clients)
OUT = Path(__file__).resolve().parents[2] / "seed" / "out"


def persona_events(attempt_id: str) -> list[dict]:
    return [json.loads(l) for l in (OUT / "telemetry" / "personas" / f"{attempt_id}.jsonl").read_text().splitlines()]


def class_events(test_id: str) -> dict[str, list[dict]]:
    by = defaultdict(list)
    with gzip.open(OUT / "telemetry" / f"class_{test_id}.jsonl.gz", "rt") as f:
        for line in f:
            e = json.loads(line)
            by[e["attempt_id"]].append(e)
    return by


def attempt_meta(con) -> dict[str, tuple[str, str]]:
    return {a: (t, ts) for a, t, ts in con.execute("SELECT attempt_id, tenant_id, test_id FROM attempt")}


def reset(attempt_ids: list[str] | None = None) -> None:
    with db.connect() as con:
        meta = attempt_meta(con)
        ids = attempt_ids or list(meta)
        con.execute("DELETE FROM attempt_event WHERE attempt_id = ANY(%s)", (ids,))
        con.execute("DELETE FROM telemetry_chunk WHERE attempt_id = ANY(%s)", (ids,))
        con.execute("UPDATE attempt SET status='in_progress', started_at=NULL, submitted_at=NULL "
                    "WHERE attempt_id = ANY(%s)", (ids,))
        con.commit()
    r = redis.client()
    for a in ids:
        t, ts = meta[a]
        prefix = f"t{t}/{ts}/{a}/"
        s3.delete_prefix(prefix)
        stale = [k for k in r.hkeys(notifier.SEEN) if k.startswith(prefix)]
        if stale:
            r.hdel(notifier.SEEN, *stale)
    for q in (settings().sqs_chunk_queue, "chunk-dlq"):
        queue.purge(q)


def completeness(con, attempt_id: str) -> dict:
    n, mx = con.execute("SELECT count(*), coalesce(max(seq_no),0) FROM attempt_event WHERE attempt_id=%s",
                        (attempt_id,)).fetchone()
    missing = [r[0] for r in con.execute(
        "SELECT g FROM generate_series(1, %s) g LEFT JOIN attempt_event e "
        "ON e.attempt_id=%s AND e.seq_no=g WHERE e.seq_no IS NULL", (mx, attempt_id))]
    chunks = con.execute("SELECT count(*) FROM telemetry_chunk WHERE attempt_id=%s", (attempt_id,)).fetchone()[0]
    status = con.execute("SELECT status FROM attempt WHERE attempt_id=%s", (attempt_id,)).fetchone()[0]
    return {"events": n, "max_seq": mx, "missing_seq": missing, "chunks": chunks, "status": status}


def ingest(attempt_ids: list[str], uploader, show: bool = False) -> dict[str, list]:
    with db.connect() as con:
        meta = attempt_meta(con)
    logs = {}
    tmp = tempfile.mkdtemp(prefix="device-")
    for a in attempt_ids:
        t, ts = meta[a]
        logs[a] = Device(a, t, ts, uploader, db_path=f"{tmp}/{a}.sqlite").run(persona_events(a))
        if show:
            print(f"\n  device log for {a}: {sum(c.n_events for c in logs[a])} events -> {len(logs[a])} chunks")
            print("   chunk  seq range   events  sealed@  uploaded@  waited")
            for c in logs[a]:
                late = f"  <- offline, waited {c.delay_s:.0f}s" if c.delay_s > 0 else ""
                print(f"   {c.chunk_no:>5}  {c.seq_from:>4}-{c.seq_to:<5}  {c.n_events:>6}  {c.ready_s:>6.0f}s  "
                      f"{c.uploaded_s:>8.0f}s  {c.delay_s:>5.0f}s{late}")
    return logs


def pump() -> dict:
    n = notifier.poll()
    stats = event_writer.drain()
    stats["notified"] = n
    return stats


def demo() -> None:
    a_main, a_off = "att_8812", "att_8912"
    print("== M3 ingestion demo ==")
    reset([a_main, a_off])
    server = upload_api.start_in_thread()
    print("0. reset demo attempts; upload-link API up on :8001")

    print(f"\n1. device -> upload-link API -> pre-signed PUT -> MinIO   ({a_main}: s_1042 GT1,  {a_off}: s_2077 GT1 with offline gap)")
    ingest([a_main, a_off], ApiUploader(), show=True)

    objs = s3.list_objects("t001/GT1/att_8812/")
    print(f"\n2. MinIO now holds {len(objs)} chunk objects for {a_main}, e.g. key: {objs[0]['Key']}")

    stats = pump()
    print(f"\n3. notifier enqueued {stats['notified']} messages -> chunk-queue -> event writer: "
          f"ok={stats['ok']} duplicate={stats['duplicate_chunk']} failed={stats['failed']} events inserted={stats['events']}")

    with db.connect() as con:
        print(f"\n4. attempt_event rows for {a_main}, Q14 (the narrated question):")
        for r in con.execute("SELECT seq_no, chunk_no, type, question_id, client_ts::time, payload FROM attempt_event "
                             "WHERE attempt_id=%s AND question_id='Q14' ORDER BY seq_no", (a_main,)):
            print("   ", r)
        print(f"\n5. nothing lost, including the offline attempt {a_off}:")
        for a in (a_main, a_off):
            print(f"   {a}: {completeness(con, a)}")
        print(f"\n   arrival order of {a_off} chunks at the writer (received_at order) - late and out of order, all stored:")
        for r in con.execute("SELECT chunk_no, seq_from, seq_to, n_events FROM telemetry_chunk "
                             "WHERE attempt_id=%s ORDER BY received_at, chunk_no", (a_off,)):
            print("   ", r)
        before = completeness(con, a_main)

    print(f"\n6. idempotency: the device retries chunk 3 of {a_main} (re-upload of the same key, as after a lost ack)")
    import time
    time.sleep(1.1)   # LastModified has 1s resolution
    c3 = [c for c in persona_chunks(a_main) if c["chunk_no"] == 3][0]
    DirectUploader().upload(c3)
    stats = pump()
    print(f"   writer: duplicate_chunk={stats['duplicate_chunk']} ok={stats['ok']} events inserted={stats['events']}")
    with db.connect() as con:
        after = completeness(con, a_main)
    print(f"   before: {before}\n   after : {after}\n   unchanged: {before == after}")
    server.should_exit = True


def persona_chunks(attempt_id: str) -> list[dict]:
    """Rebuild the chunk payloads the device produced (same sealing rules) without uploading."""
    class Capture:
        def __init__(self): self.sent = []
        def upload(self, payload): self.sent.append(payload); return ""
    cap = Capture()
    with db.connect() as con:
        t, ts = attempt_meta(con)[attempt_id]
    Device(attempt_id, t, ts, cap).run(persona_events(attempt_id))
    return cap.sent


def ingest_all() -> None:
    with db.connect() as con:
        meta = attempt_meta(con)
    personas = [a for a in meta if (OUT / "telemetry" / "personas" / f"{a}.jsonl").exists()]
    server = upload_api.start_in_thread()
    print(f"persona attempts via link API: {len(personas)}")
    ingest(personas, ApiUploader())
    direct = DirectUploader()
    tests = sorted({ts for _, (_, ts) in meta.items() if ts != "GT4"})
    n = 0
    for tid in tests:
        for a, evs in class_events(tid).items():
            t, _ = meta[a]
            Device(a, t, tid, direct).run(evs)
            n += 1
    print(f"class attempts uploaded directly: {n}")
    print("writer:", pump())
    with db.connect() as con:
        print(con.execute("SELECT count(*) FILTER (WHERE status='submitted'), count(*) FROM attempt").fetchone(),
              "attempts submitted/total;", con.execute("SELECT count(*) FROM attempt_event").fetchone()[0], "events")
    server.should_exit = True


if __name__ == "__main__":
    {"demo": demo, "all": ingest_all, "reset": reset}[sys.argv[1] if len(sys.argv) > 1 else "demo"]()
