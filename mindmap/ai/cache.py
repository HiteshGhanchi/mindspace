"""AI output cache. Key = (subject, prompt_type, input_hash, prompt_version), stored in Postgres.
A per-key Redis lock stops two workers paying for the same call. A second pipeline run is all hits."""
from __future__ import annotations

import hashlib
import json
import time
import uuid

from psycopg.types.json import Jsonb

from mindmap.common import redis as redis_client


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


class KeyLock:
    """Per-key lock (Redis SET NX EX). try_lock() returns a token or None if someone else holds it."""

    def __init__(self, client=None, ttl_s: int = 120):
        self.r, self.ttl = client or redis_client.client(), ttl_s

    @staticmethod
    def _k(subject, ptype, ihash, version):
        return f"aicache:lock:{subject}:{ptype}:{ihash}:{version}"

    def try_lock(self, subject, ptype, ihash, version) -> str | None:
        token = uuid.uuid4().hex
        return token if self.r.set(self._k(subject, ptype, ihash, version), token, nx=True, ex=self.ttl) else None

    def release(self, subject, ptype, ihash, version, token: str) -> None:
        k = self._k(subject, ptype, ihash, version)
        if self.r.get(k) == token:
            self.r.delete(k)


def wait_for(con, subject, ptype, ihash, version, timeout_s: float = 30, poll_s: float = 0.25) -> dict | None:
    end = time.time() + timeout_s
    while time.time() < end:
        out = get(con, subject, ptype, ihash, version)
        con.commit()
        if out is not None:
            return out
        time.sleep(poll_s)
    return None
