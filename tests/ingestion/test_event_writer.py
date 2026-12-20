"""M3 guards. DB-backed tests are skipped when Postgres is not reachable (run `make up` first)."""
import datetime as dt

import pytest
from pydantic import ValidationError

from mindmap.ingestion.event_writer import ingest_chunk
from mindmap.ingestion.models import Chunk

TEST_ATTEMPT = "att_test_m3"


def make_chunk(chunk_no, seq_from, seq_to, attempt=TEST_ATTEMPT):
    base = dt.datetime(2026, 12, 1, 10, 0, 0)
    ev = [{"event_id": f"ev_{attempt}_{i:04d}", "attempt_id": attempt, "seq_no": i,
           "client_ts": (base + dt.timedelta(seconds=i)).isoformat(), "mono_ms": 1000 * i,
           "type": "question_entered" if i % 2 else "question_left", "question_id": "Q1", "payload": {}}
          for i in range(seq_from, seq_to + 1)]
    return Chunk.model_validate({"attempt_id": attempt, "tenant_id": "001", "test_id": "GT4",
                                 "chunk_no": chunk_no, "seq_from": seq_from, "seq_to": seq_to, "events": ev})


@pytest.fixture
def con():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    c.execute("DELETE FROM attempt_event WHERE attempt_id=%s", (TEST_ATTEMPT,))
    c.execute("DELETE FROM telemetry_chunk WHERE attempt_id=%s", (TEST_ATTEMPT,))
    c.execute("DELETE FROM attempt WHERE attempt_id=%s", (TEST_ATTEMPT,))
    c.execute("INSERT INTO attempt (attempt_id, tenant_id, student_id, test_id) VALUES (%s,'001','b_001','GT4')",
              (TEST_ATTEMPT,))
    c.commit()
    yield c
    c.execute("DELETE FROM attempt_event WHERE attempt_id=%s", (TEST_ATTEMPT,))
    c.execute("DELETE FROM telemetry_chunk WHERE attempt_id=%s", (TEST_ATTEMPT,))
    c.execute("DELETE FROM attempt WHERE attempt_id=%s", (TEST_ATTEMPT,))
    c.commit()
    c.close()


def count(con):
    return con.execute("SELECT count(*) FROM attempt_event WHERE attempt_id=%s", (TEST_ATTEMPT,)).fetchone()[0]


def test_duplicate_chunk_is_ignored(con):
    chunk = make_chunk(1, 1, 10)
    assert ingest_chunk(con, chunk, chunk.key) == {"status": "ok", "inserted": 10}
    assert ingest_chunk(con, chunk, chunk.key) == {"status": "duplicate_chunk", "inserted": 0}
    assert count(con) == 10
    assert con.execute("SELECT count(*) FROM telemetry_chunk WHERE attempt_id=%s", (TEST_ATTEMPT,)).fetchone()[0] == 1


def test_overlapping_events_are_skipped_individually(con):
    a = make_chunk(1, 1, 10)
    ingest_chunk(con, a, a.key)
    b = make_chunk(2, 6, 15)           # client re-chunked after a crash: events 6-10 already stored
    assert ingest_chunk(con, b, b.key) == {"status": "ok", "inserted": 5}
    assert count(con) == 15


def test_out_of_order_chunks_lose_nothing(con):
    for no, lo, hi in [(3, 21, 30), (1, 1, 10), (2, 11, 20)]:
        c = make_chunk(no, lo, hi)
        ingest_chunk(con, c, c.key)
    assert count(con) == 30


def test_wrong_key_is_rejected(con):
    chunk = make_chunk(1, 1, 5)
    with pytest.raises(ValueError):
        ingest_chunk(con, chunk, "t001/GT4/other/1-5.json.gz")
    assert count(con) == 0            # transaction rolled back


def test_non_contiguous_chunk_fails_validation():
    with pytest.raises(ValidationError):
        c = make_chunk(1, 1, 5)
        d = c.model_dump(mode="json")
        d["events"] = d["events"][:2] + d["events"][3:]
        Chunk.model_validate(d)
