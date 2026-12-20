"""M2: local and cloud adapters. The Postgres versions of what Redis does run against the local test database."""
import time

import pytest

from mindmap.ai.cache import KeyLock
from mindmap.ai.ratelimit import PgTokenBucket
from mindmap.common import db, kv


def test_db_guard_never_mixes_local_and_cloud():
    neon = "postgresql://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"
    local = "postgresql://mindmap:mindmap@localhost:5433/mindmap"
    with pytest.raises(RuntimeError, match="remote"):
        db.check(neon, "local")
    with pytest.raises(RuntimeError, match="localhost"):
        db.check(local, "cloud")
    db.check(local, "local"); db.check(neon, "cloud")


def test_env_must_be_local_or_cloud(monkeypatch):
    from mindmap.common import settings
    monkeypatch.setenv("ENV", "staging")
    with pytest.raises(SystemExit):
        settings.env_name()


@pytest.fixture
def pg():
    import psycopg
    try:
        db.connect().close()
    except (psycopg.OperationalError, RuntimeError):
        pytest.skip("local Postgres not running")


def test_postgres_lock_is_exclusive_expires_and_releases(pg):
    lock = KeyLock(ttl_s=1)
    lock.r = None                                       # force the Postgres implementation
    k = ("subj", "ruling", f"h{time.time()}", "v1")
    t1 = lock.try_lock(*k)
    assert t1 and lock.try_lock(*k) is None             # second worker is refused
    time.sleep(1.2)
    t2 = lock.try_lock(*k)
    assert t2 and t2 != t1                              # expired lock can be taken over
    lock.release(*k, t1)                                # a stale token cannot release the new owner's lock
    assert lock.try_lock(*k) is None
    lock.release(*k, t2)
    assert lock.try_lock(*k)
    lock.release(*k, lock.try_lock(*k) or "x")


def test_postgres_token_bucket_limits_rate(pg):
    b = PgTokenBucket(f"t{time.time()}", rate_per_s=20, burst=3)
    t0 = time.time()
    for _ in range(7):
        b.acquire()
    assert 0.15 <= time.time() - t0 < 1.5


def test_seen_map_in_postgres(pg, monkeypatch):
    monkeypatch.setattr(kv, "use_redis", lambda: False)
    name = f"seen{time.time()}"
    kv.set_many(name, {"t001/GT1/a/1": "x", "t001/GT1/b/1": "y"})
    kv.set_many(name, {"t001/GT1/a/1": "x2"})
    assert kv.get_all(name) == {"t001/GT1/a/1": "x2", "t001/GT1/b/1": "y"}
    kv.delete_prefix(name, "t001/GT1/a/")
    assert kv.get_all(name) == {"t001/GT1/b/1": "y"}
    kv.delete_prefix(name, "t001/")
    assert kv.get_all(name) == {}
