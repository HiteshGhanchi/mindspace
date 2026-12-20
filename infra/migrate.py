"""Apply db/migrations/*.sql to the database in DATABASE_URL (all files are idempotent).

  python -m infra.migrate            apply every migration, then list the tables
Runs against whatever ENV selects (local Docker or Neon); db.connect() refuses a mismatch.
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg

from mindmap.common import db
from mindmap.common.settings import ROOT, settings


def main() -> None:
    host = urlparse(settings().database_url).hostname
    with db.connect() as con:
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
