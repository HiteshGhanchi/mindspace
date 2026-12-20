"""Apply db/migrations/*.sql to the database in DATABASE_URL (all files are idempotent).

  python -m infra.migrate            apply every migration, then list the tables
Refuses to run if DATABASE_URL points at localhost unless --allow-local is given, so a cloud run cannot silently hit Docker.
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg

from mindmap.common.settings import ROOT, settings


def main() -> None:
    url = settings().database_url
    host = urlparse(url).hostname
    if host in ("localhost", "127.0.0.1") and "--allow-local" not in sys.argv:
        sys.exit(f"DATABASE_URL points at {host}; pass --allow-local if that is what you want")
    with psycopg.connect(url, autocommit=False) as con:
        have = con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'").fetchone()[0]
        print(f"connected to {host}: {have} tables before")
        for f in sorted((ROOT / "db" / "migrations").glob("*.sql")):
            con.execute(f.read_text())
            con.commit()
            print("applied", f.name)
        tabs = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY 1")]
        print(f"{len(tabs)} tables:", ", ".join(tabs))


if __name__ == "__main__":
    main()
