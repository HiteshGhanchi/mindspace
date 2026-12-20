"""Redis client."""
from __future__ import annotations

import redis as _redis

from .settings import settings


def client() -> "_redis.Redis":
    return _redis.Redis.from_url(settings().redis_url, decode_responses=True)
