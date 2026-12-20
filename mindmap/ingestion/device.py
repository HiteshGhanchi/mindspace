"""Device simulator: records events to a local SQLite log and uploads a gzip chunk every N seconds.

Time is simulated (event mono_ms drives the clock), so a 60-minute test replays instantly.
Offline behaviour: while connection_lost is in effect, sealed chunks wait in the local outbox;
on connection_restored the backlog is uploaded (newest first, to exercise out-of-order arrival).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import httpx

from mindmap.common import s3
from mindmap.ingestion.models import chunk_key, encode


class ApiUploader:
    """Asks the upload-link API for a pre-signed URL, then PUTs the chunk (the real device path)."""

    def __init__(self, api_base: str = "http://127.0.0.1:8001"):
        self.api_base = api_base

    def upload(self, payload: dict) -> str:
        link = httpx.post(f"{self.api_base}/v1/upload-link", json={
            "attempt_id": payload["attempt_id"], "seq_from": payload["seq_from"], "seq_to": payload["seq_to"]})
        link.raise_for_status()
        r = httpx.put(link.json()["url"], content=encode(payload))
        r.raise_for_status()
        return link.json()["key"]


class DirectUploader:
    """Bulk mode for the 200-student class: skips the link API, writes the same key straight to S3."""

    def upload(self, payload: dict) -> str:
        key = chunk_key(payload["tenant_id"], payload["test_id"], payload["attempt_id"],
                        payload["seq_from"], payload["seq_to"])
        s3.put_bytes(key, encode(payload))
        return key


@dataclass
class ChunkLog:
    chunk_no: int
    seq_from: int
    seq_to: int
    n_events: int
    ready_s: float
    uploaded_s: float | None = None

    @property
    def delay_s(self) -> float:
        return (self.uploaded_s or self.ready_s) - self.ready_s


class Device:
    def __init__(self, attempt_id: str, tenant_id: str, test_id: str, uploader, interval_s: int = 300,
                 db_path: str = ":memory:"):
        self.meta = {"attempt_id": attempt_id, "tenant_id": tenant_id, "test_id": test_id}
        self.uploader, self.interval = uploader, interval_s
        self.log = sqlite3.connect(db_path)
        self.log.executescript("""
            CREATE TABLE IF NOT EXISTS events (seq_no INTEGER PRIMARY KEY, body TEXT, chunk_no INTEGER);
            CREATE TABLE IF NOT EXISTS outbox (chunk_no INTEGER PRIMARY KEY, seq_from INT, seq_to INT,
                                               ready_s REAL, state TEXT);""")

    def run(self, events: list[dict]) -> list[ChunkLog]:
        import json
        t0 = events[0]["mono_ms"]
        online, window, chunk_no = True, 1, 0
        current: list[dict] = []
        backlog: list[tuple[dict, ChunkLog]] = []
        logs: list[ChunkLog] = []

        def seal(ready_s: float):
            nonlocal chunk_no, current
            if not current:
                return
            chunk_no += 1
            payload = {**self.meta, "chunk_no": chunk_no, "seq_from": current[0]["seq_no"],
                       "seq_to": current[-1]["seq_no"], "events": current}
            cl = ChunkLog(chunk_no, payload["seq_from"], payload["seq_to"], len(current), ready_s)
            self.log.execute("INSERT INTO outbox VALUES (?,?,?,?,'pending')",
                             (chunk_no, cl.seq_from, cl.seq_to, ready_s))
            self.log.executemany("UPDATE events SET chunk_no=? WHERE seq_no=?",
                                 [(chunk_no, e["seq_no"]) for e in current])
            logs.append(cl)
            current = []
            if online:
                send(payload, cl, ready_s)
            else:
                backlog.append((payload, cl))

        def send(payload: dict, cl: ChunkLog, now_s: float):
            self.uploader.upload(payload)
            cl.uploaded_s = now_s
            self.log.execute("UPDATE outbox SET state='uploaded' WHERE chunk_no=?", (cl.chunk_no,))

        def flush(now_s: float):
            for payload, cl in reversed(backlog):   # newest first: arrivals are out of order on purpose
                send(payload, cl, now_s)
            backlog.clear()

        for e in events:
            t = (e["mono_ms"] - t0) / 1000
            while t >= window * self.interval:
                seal(window * self.interval)
                window += 1
            self.log.execute("INSERT INTO events (seq_no, body) VALUES (?,?)", (e["seq_no"], json.dumps(e)))
            current.append(e)
            if e["type"] == "connection_lost":
                online = False
            elif e["type"] == "connection_restored":
                online = True
                flush(t)
            elif e["type"] == "attempt_submitted":
                seal(t)
        seal(t)
        online = True
        flush(t)
        self.log.commit()
        return logs
