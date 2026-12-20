"""Postgres connection helper."""
from __future__ import annotations

import psycopg

from .settings import settings


def connect(**kw) -> psycopg.Connection:
    return psycopg.connect(settings().database_url, **kw)
