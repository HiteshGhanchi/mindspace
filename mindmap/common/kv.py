"""'Seen objects' map for the notifier: Redis hash locally, a Postgres table in the cloud."""
from __future__ import annotations

from mindmap.common import db
from mindmap.common.settings import use_redis


def get_all(name: str) -> dict[str, str]:
    if use_redis():
        from mindmap.common import redis
        return redis.client().hgetall(name)
    with db.connect() as con:
        return dict(con.execute("SELECT k, v FROM kv_seen WHERE name=%s", (name,)).fetchall())


def set_many(name: str, mapping: dict[str, str]) -> None:
    if not mapping:
        return
    if use_redis():
        from mindmap.common import redis
        redis.client().hset(name, mapping=mapping)
        return
    with db.connect() as con:
        con.cursor().executemany("INSERT INTO kv_seen (name, k, v) VALUES (%s,%s,%s) ON CONFLICT (name, k) DO UPDATE SET v=EXCLUDED.v",
                                 [(name, k, v) for k, v in mapping.items()])
        con.commit()


def delete_prefix(name: str, prefix: str) -> None:
    if use_redis():
        from mindmap.common import redis
        r = redis.client()
        stale = [k for k in r.hkeys(name) if k.startswith(prefix)]
        if stale:
            r.hdel(name, *stale)
        return
    with db.connect() as con:
        con.execute("DELETE FROM kv_seen WHERE name=%s AND k LIKE %s", (name, prefix.replace("%", "") + "%"))
        con.commit()
