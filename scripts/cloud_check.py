"""End-to-end check of the DEPLOYED system:  ENV=cloud AWS_PROFILE=mindmap python -m scripts.cloud_check

Uses only the public API URL and plain HTTP uploads (like a browser), then reads Neon to prove each hop worked:
  start attempt -> pre-signed upload of 2 chunks -> S3 notification -> SQS -> event-writer Lambda -> Neon
  re-upload of chunk 1 (must be ignored) -> photo via pre-signed link -> SQS -> photo-intake Lambda -> Neon
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import time
from pathlib import Path

import httpx

from mindmap.common import db
from mindmap.common.settings import ROOT

API = dict(l.strip().split("=", 1) for l in (ROOT / "infra/aws/outputs.env").read_text().splitlines() if "=" in l)["API_BASE"]
TYPES = ["attempt_started", "question_entered", "answer_set", "marked_for_review", "question_left", "question_entered", "answer_set",
         "answer_cleared", "app_backgrounded", "app_foregrounded", "connection_lost", "connection_restored",
         "strategy_nudge_shown", "strategy_nudge_followed", "question_left", "attempt_submitted"]


def post(path, body):
    r = httpx.post(API + path, json=body, timeout=60)
    r.raise_for_status()
    return r.json()


def chunk(aid, no, lo, hi):
    base = dt.datetime(2026, 12, 20, 12, 0, 0)
    ev = [{"event_id": f"ev_{aid}_{i:04d}", "attempt_id": aid, "seq_no": i, "client_ts": (base + dt.timedelta(seconds=i)).isoformat() + "Z",
           "mono_ms": 1000 * i, "type": TYPES[i - 1], "question_id": None if i in (1, 11, 12, 16) else "Q1", "payload": {}} for i in range(lo, hi + 1)]
    return {"attempt_id": aid, "tenant_id": "001", "test_id": "DM1", "chunk_no": no, "seq_from": lo, "seq_to": hi, "events": ev}


def put_chunk(aid, c):
    link = post("/v1/upload-link", {"attempt_id": aid, "seq_from": c["seq_from"], "seq_to": c["seq_to"]})
    httpx.put(link["url"], content=gzip.compress(json.dumps(c).encode()), timeout=60).raise_for_status()
    return link["key"]


def wait(fn, what, secs=240):
    t0 = time.time()
    while time.time() - t0 < secs:
        v = fn()
        if v:
            print(f"   {what}: {time.time() - t0:.1f}s")
            return v
        time.sleep(1.5)
    raise SystemExit(f"timed out waiting for {what}")


def main() -> None:
    print("API", API)
    print("health:", httpx.get(API + "/health").json())
    s = post("/api/exam/start", {"name": "cloud-check"})
    aid = s["attempt_id"]
    print("1. attempt", aid)
    c1, c2 = chunk(aid, 1, 1, 8), chunk(aid, 2, 9, 16)
    k1, k2 = put_chunk(aid, c1), put_chunk(aid, c2)
    print("2. uploaded", k1, "and", k2)
    with db.connect() as con:
        n = lambda: con.execute("SELECT count(*) FROM attempt_event WHERE attempt_id=%s", (aid,)).fetchone()[0]
        wait(lambda: (con.commit() or n()) == 16, "16 events in Neon")
        print("   chunks:", con.execute("SELECT chunk_no, seq_from, seq_to, n_events FROM telemetry_chunk WHERE attempt_id=%s ORDER BY 1", (aid,)).fetchall(),
              "| status:", con.execute("SELECT status FROM attempt WHERE attempt_id=%s", (aid,)).fetchone()[0])
        print("   types stored:", sorted({r[0] for r in con.execute("SELECT type FROM attempt_event WHERE attempt_id=%s", (aid,))}) == sorted(set(TYPES)))
        time.sleep(1.1)
        put_chunk(aid, c1)                                   # duplicate upload of chunk 1
        print("3. re-uploaded chunk 1 (duplicate); waiting 20 s for the Lambda to see it")
        time.sleep(20)
        con.commit()
        print("   events after duplicate:", n(), "(must still be 16) | chunk rows:", con.execute("SELECT count(*) FROM telemetry_chunk WHERE attempt_id=%s", (aid,)).fetchone()[0])
        photo = ROOT / "photos/real/q14_substitution_integral.jpg"
        links = post(f"/api/exam/{aid}/photo-links", {"items": [{"question_id": "Q3", "count": 1}]})["links"]
        httpx.put(links[0]["url"], content=photo.read_bytes(), headers={"content-type": "image/jpeg"}, timeout=60).raise_for_status()
        print("4. photo uploaded to", links[0]["key"])
        row = wait(lambda: (con.commit() or con.execute("SELECT status, quality, blur_score, phash FROM rough_work_ref WHERE attempt_id=%s", (aid,)).fetchone()), "photo row in Neon")
        print("   rough_work_ref:", row)
        print("   server view API:", {k: v for k, v in httpx.get(f"{API}/api/exam/{aid}/server").json().items() if k in ("status", "total_events")})
    print("OK, attempt", aid)


if __name__ == "__main__":
    main()
