"""Redis client (local mode only; the cloud keeps that state in Postgres)."""
from __future__ import annotations

from .settings import settings


def client():
    import redis as _redis                     # imported lazily: the Lambda package does not ship it
    return _redis.Redis.from_url(settings().redis_url, decode_responses=True)
