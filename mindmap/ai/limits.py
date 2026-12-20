"""Per-visitor daily limits (analysis runs, strategy generations), counted per UTC day in Postgres."""
from __future__ import annotations

import hashlib

from mindmap.common import db
from mindmap.common.settings import rules


class LimitReached(Exception):
    def __init__(self, kind: str, cap: int):
        super().__init__(f"daily limit reached: {cap} {kind} runs per day")
        self.kind, self.cap = kind, cap


def visitor(ip: str | None) -> str:
    return hashlib.sha256((ip or "unknown").encode()).hexdigest()[:16]      # never store the raw IP


def consume(kind: str, who: str) -> int:
    """Count one use; raises LimitReached when the visitor is over today's cap. Returns uses left."""
    cap = rules()["ai"]["limits_per_day"][kind]
    with db.connect() as con:
        n = con.execute("INSERT INTO usage_limit (day, who, kind, n) VALUES ((now() at time zone 'utc')::date, %s, %s, 1) "
                        "ON CONFLICT (day, who, kind) DO UPDATE SET n = usage_limit.n + 1 RETURNING n", (who, kind)).fetchone()[0]
        if n > cap:
            con.execute("UPDATE usage_limit SET n = n - 1 WHERE day=(now() at time zone 'utc')::date AND who=%s AND kind=%s", (who, kind))
            con.commit()
            raise LimitReached(kind, cap)
        con.commit()
    return cap - n
