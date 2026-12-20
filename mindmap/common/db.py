"""Postgres connection helper with a guard so local and cloud can never be mixed up."""
from __future__ import annotations

from urllib.parse import urlparse

import psycopg

from .settings import settings


def check(url: str, env: str) -> None:
    local = urlparse(url).hostname in ("localhost", "127.0.0.1", "::1")
    if env == "local" and not local:
        raise RuntimeError("ENV=local but DATABASE_URL is not localhost: refusing to touch a remote database")
    if env == "cloud" and local:
        raise RuntimeError("ENV=cloud but DATABASE_URL is localhost")


def connect(**kw) -> psycopg.Connection:
    s = settings()
    check(s.database_url, s.env)
    return psycopg.connect(s.database_url, **kw)
