"""AI output cache. Key = (subject, prompt_type, input_hash, prompt_version), stored in Postgres.
A per-key Redis lock stops two workers paying for the same call. A second pipeline run is all hits."""
from __future__ import annotations

import hashlib
import json
import time
import uuid

from psycopg.types.json import Jsonb

from mindmap.common import db, redis as redis_client
from mindmap.common.settings import use_redis


def input_hash(*parts: str) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode())
        h.update(b"\x00")
    return h.hexdigest()[:20]


def get(con, subject: str, ptype: str, ihash: str, version: str) -> dict | None:
    row = con.execute("SELECT output FROM ai_cache WHERE subject=%s AND prompt_type=%s AND input_hash=%s "
                      "AND prompt_version=%s", (subject, ptype, ihash, version)).fetchone()
    return row[0] if row else None


def put(con, subject: str, ptype: str, ihash: str, version: str, output: dict, model: str) -> None:
    con.execute("INSERT INTO ai_cache (subject, prompt_type, input_hash, prompt_version, output, model) "
                "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (subject, ptype, ihash, version, Jsonb(output), model))


def _lock_key(subject, ptype, ihash, version):
    return f"aicache:lock:{subject}:{ptype}:{ihash}:{version}"


class KeyLock:
    """Per-key lock. try_lock() returns a token or None if someone else holds it.
    Redis SET NX EX locally; a Postgres row with an expiry in the cloud (no Redis there)."""

    def __init__(self, client=None, ttl_s: int = 120):
        self.ttl = ttl_s
        self.r = client if client is not None else (redis_client.client() if use_redis() else None)

    _k = staticmethod(_lock_key)

    def try_lock(self, subject, ptype, ihash, version) -> str | None:
        token, key = uuid.uuid4().hex, _lock_key(subject, ptype, ihash, version)
        if self.r is not None:
            return token if self.r.set(key, token, nx=True, ex=self.ttl) else None
        with db.connect() as con:
            row = con.execute(
                "INSERT INTO ai_lock (key, token, expires_at) VALUES (%s,%s, now() + make_interval(secs => %s)) "
                "ON CONFLICT (key) DO UPDATE SET token=EXCLUDED.token, expires_at=EXCLUDED.expires_at WHERE ai_lock.expires_at < now() "
                "RETURNING token", (key, token, self.ttl)).fetchone()
            con.commit()
        return row[0] if row else None

    def release(self, subject, ptype, ihash, version, token: str) -> None:
        key = _lock_key(subject, ptype, ihash, version)
        if self.r is not None:
            if self.r.get(key) == token:
                self.r.delete(key)
            return
        with db.connect() as con:
            con.execute("DELETE FROM ai_lock WHERE key=%s AND token=%s", (key, token))
            con.commit()


def wait_for(con, subject, ptype, ihash, version, timeout_s: float = 30, poll_s: float = 0.25) -> dict | None:
    end = time.time() + timeout_s
    while time.time() < end:
        out = get(con, subject, ptype, ihash, version)
        con.commit()
        if out is not None:
            return out
        time.sleep(poll_s)
    return None
