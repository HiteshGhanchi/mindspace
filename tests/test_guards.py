"""The five non-negotiable guards, in one place:  make guards

 (a) no prompt contains raw event rows, event_ids or base64 of past photos
 (b) insight and strategy prompts <= 1,500 tokens after 10 tests; prompt size does not grow with tests
 (c) an approach_id outside the question's list is rejected
 (d) re-running the pipeline makes no new AI calls
 (e) a duplicate chunk is ignored
Most need the stack up and the pipeline run (make up, make seed, make demo / analyze); otherwise they skip.
"""
import datetime as dt
import re
import statistics

import pytest

from mindmap.ai.schemas import CHECKS, validate_ruling
from mindmap.common.settings import rules

BUDGET = rules()["tokens"]["prompt_budget"]
BASE64_RUN = re.compile(r"[A-Za-z0-9+/=]{200,}")
RAW_MARKERS = ("ev_att_", "event_id", "seq_no", "mono_ms", "client_ts", "question_entered", "question_left",
               "answer_set", "app_backgrounded", "/9j/", "iVBOR", "data:image")


@pytest.fixture(scope="module")
def con():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    if not c.execute("SELECT 1 FROM strategy_plan LIMIT 1").fetchone():
        pytest.skip("run the pipeline first (make analyze && make strategy)")
    yield c
    c.close()


def assert_clean(text: str, where: str):
    for m in RAW_MARKERS:
        assert m not in text, f"{where}: contains {m!r}"
    assert not BASE64_RUN.search(text), f"{where}: contains a long base64-looking run"


# ---- (a) ---------------------------------------------------------------------------------------------
def test_guard_a_no_raw_events_ids_or_base64_in_any_prompt(con):
    from mindmap.analysis import s4_ruling
    n = 0
    ids = [r[0] for r in con.execute("SELECT attempt_id FROM attempt a JOIN student s USING (student_id) WHERE NOT s.is_background")]
    for it in s4_ruling.load_inputs(con, ids):                       # AI call #1: rebuilt exactly as sent
        system, user = s4_ruling.prompt_for(it)
        assert_clean(system + user, f"ruling {it['attempt_id']}:{it['question_id']}")
        assert it["n_photos"] <= rules()["ingestion"]["max_photos_per_question"]
        # photos come from THIS attempt and THIS question only: never past tests' rough work
        assert all(f"/{it['attempt_id']}/{it['question_id']}/" in k for k in it["photo_keys"]), it["photo_keys"]
        n += 1
    assert n > 100
    for (p,) in con.execute("SELECT prompt_text FROM test_insight"):   # AI call #2
        assert_clean(p, "insight")
    for (p,) in con.execute("SELECT prompt_text FROM strategy_plan"):  # AI call #3
        assert_clean(p, "strategy")


# ---- (b) ---------------------------------------------------------------------------------------------
def test_guard_b_prompts_stay_flat_and_under_budget_over_10_tests(con):
    from mindmap.ai import token_proof
    rows = token_proof.series()
    assert len(rows) == 10
    mm, naive = [r["mindmap"] for r in rows], [r["naive"] for r in rows]
    assert max(mm) <= BUDGET, mm                                     # insight prompt after 1..10 tests
    assert naive == sorted(naive) and naive[-1] > 8 * naive[0]       # naive dump grows with every test
    slope_mm = statistics.linear_regression(range(10), mm).slope
    slope_naive = statistics.linear_regression(range(10), naive).slope
    assert abs(slope_mm) < 25 and slope_naive > 10_000, (slope_mm, slope_naive)   # ours flat, naive linear
    for sid, ptok in con.execute("SELECT student_id, prompt_tokens FROM strategy_plan"):
        assert ptok <= BUDGET, (sid, ptok)                           # strategy prompt (profile is fixed-size)
    for a, ptok in con.execute("SELECT attempt_id, prompt_tokens FROM test_insight"):
        assert ptok <= BUDGET, (a, ptok)


def test_guard_b_profile_is_fixed_size(con):
    rows = [r[0] for r in con.execute("SELECT (snapshot->>'rows')::int FROM profile_snapshot")]
    assert set(rows) == {44}


# ---- (c) ---------------------------------------------------------------------------------------------
def good(**kw):
    r = {"approach_id": "Q14_A2", "matches_specified": False, "other_description": None, "error_type": "none",
         "error_step": None, "checks": {k: True for k in CHECKS}, "confidence": 0.9}
    r.update(kw)
    return r


def test_guard_c_approach_outside_the_list_is_rejected(con):
    ids = ["Q14_A1", "Q14_A2", "Q14_A3", "Q14_OTHER"]
    assert validate_ruling(good(), ids, "Q14_A1").approach_id == "Q14_A2"
    for bad in ("Q14_A9", "Q15_A1", "king's property", ""):
        with pytest.raises(ValueError):
            validate_ruling(good(approach_id=bad), ids, "Q14_A1")
    outside = con.execute("""SELECT count(*) FROM ai_ruling r JOIN attempt a USING (attempt_id)
        LEFT JOIN approach ap ON ap.test_id=a.test_id AND ap.approach_id=r.approach_id WHERE ap.approach_id IS NULL""").fetchone()[0]
    assert outside == 0                                              # nothing outside the list ever reached the table


# ---- (d) ---------------------------------------------------------------------------------------------
def test_guard_d_rerunning_the_pipeline_makes_no_new_ai_calls(con):
    from mindmap.analysis import s4_ruling
    from mindmap.memory import layer2_insight
    from mindmap.strategy import run as strategy_run

    def calls():
        con.commit()
        return con.execute("SELECT count(*) FROM token_ledger WHERE NOT cache_hit").fetchone()[0]
    before = calls()
    persona = {}
    for t, a in con.execute("SELECT a.test_id, a.attempt_id FROM attempt a JOIN student s USING (student_id) "
                            "WHERE NOT s.is_background ORDER BY 1,2"):
        persona.setdefault(t, []).append(a)
    for t, ids in persona.items():
        s4_ruling.run_bundle(t, ids)                                 # AI call #1
        layer2_insight.run_bundle(t, ids)                            # AI call #2
    strategy_run.run("GT4")                                          # AI call #3
    assert calls() == before
    assert con.execute("SELECT count(*) FROM token_ledger WHERE cache_hit").fetchone()[0] >= before // 2


# ---- (e) ---------------------------------------------------------------------------------------------
def test_guard_e_duplicate_chunk_is_ignored(con):
    from mindmap.ingestion.event_writer import ingest_chunk
    from mindmap.ingestion.models import Chunk
    aid = "att_guard_e"
    con.execute("DELETE FROM attempt_event WHERE attempt_id=%s", (aid,))
    con.execute("DELETE FROM telemetry_chunk WHERE attempt_id=%s", (aid,))
    con.execute("DELETE FROM attempt WHERE attempt_id=%s", (aid,))
    con.execute("INSERT INTO attempt (attempt_id, tenant_id, student_id, test_id) VALUES (%s,'001','b_002','GT4')", (aid,))
    con.commit()
    base = dt.datetime(2026, 12, 27, 10, 0, 0)
    ev = [{"event_id": f"ev_{aid}_{i:04d}", "attempt_id": aid, "seq_no": i, "client_ts": (base + dt.timedelta(seconds=i)).isoformat(),
           "mono_ms": 1000 * i, "type": "question_entered" if i % 2 else "question_left", "question_id": "Q1", "payload": {}}
          for i in range(1, 9)]
    chunk = Chunk.model_validate({"attempt_id": aid, "tenant_id": "001", "test_id": "GT4", "chunk_no": 1, "seq_from": 1,
                                  "seq_to": 8, "events": ev})
    try:
        assert ingest_chunk(con, chunk, chunk.key) == {"status": "ok", "inserted": 8}
        assert ingest_chunk(con, chunk, chunk.key) == {"status": "duplicate_chunk", "inserted": 0}
        assert con.execute("SELECT count(*) FROM attempt_event WHERE attempt_id=%s", (aid,)).fetchone()[0] == 8
        assert con.execute("SELECT count(*) FROM telemetry_chunk WHERE attempt_id=%s", (aid,)).fetchone()[0] == 1
    finally:
        con.rollback()
        con.execute("DELETE FROM attempt_event WHERE attempt_id=%s", (aid,))
        con.execute("DELETE FROM telemetry_chunk WHERE attempt_id=%s", (aid,))
        con.execute("DELETE FROM attempt WHERE attempt_id=%s", (aid,))
        con.commit()
