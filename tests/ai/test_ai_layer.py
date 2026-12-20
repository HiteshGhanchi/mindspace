"""M6 guards. Pure tests need no infrastructure; Redis/DB tests skip when the stack is down."""
import json
import time
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from mindmap.ai import cache, ledger
from mindmap.ai.client import (AIRequest, AIResponse, BatchClient, FixtureMissing, LiveClient, RecordedClient,
                               fixture_path)
from mindmap.ai.prompts import ruling as P
from mindmap.ai.schemas import CHECKS, parse_json, validate_ruling
from mindmap.ai.tokens import count_text, image_tokens

IDS = ["Q14_A1", "Q14_A2", "Q14_A3", "Q14_OTHER"]


def good(**kw):
    r = {"approach_id": "Q14_A2", "matches_specified": False, "other_description": None, "error_type": "none",
         "error_step": None, "checks": {k: True for k in CHECKS}, "confidence": 0.9}
    r.update(kw)
    return r


# ---- guard (c): an approach_id outside the list is rejected ------------------------------------
def test_valid_ruling_passes():
    assert validate_ruling(good(), IDS, "Q14_A1").approach_id == "Q14_A2"


def test_approach_outside_list_is_rejected():
    with pytest.raises(ValueError, match="not in"):
        validate_ruling(good(approach_id="Q14_A9"), IDS, "Q14_A1")


@pytest.mark.parametrize("bad", [
    {"matches_specified": True},                                   # claims A1 but says A2
    {"approach_id": "Q14_OTHER", "matches_specified": False},      # OTHER without description
    {"error_type": "none", "error_step": 2},
    {"confidence": 1.4},
    {"error_type": "mystery"},
    {"checks": {"steps_shown": True}},
])
def test_other_invalid_rulings_are_rejected(bad):
    with pytest.raises((ValueError, ValidationError)):
        validate_ruling(good(**bad), IDS, "Q14_A1")


def test_parse_json_tolerates_fences_and_preamble():
    assert parse_json('Here you go:\n```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(ValueError):
        parse_json("no json here")


# ---- guard (a, ruling side): the prompt carries one question, no raw telemetry -----------------
ITEM = {"question_id": "Q14", "section": "Maths", "concept": "definite_integrals", "difficulty": 4,
        "stem": "Evaluate ...", "answer_key": "B", "student_answer": "B", "status": "correct",
        "labels": ["slow_correct"], "time_ratio": 2.3, "speed_bucket": "slow", "n_photos": 1,
        "approaches": [{"approach_id": i, "label": i, "is_specified": i.endswith("A1"),
                        "reference_steps": ["s1"] if i.endswith("A1") else []} for i in IDS]}


def test_ruling_prompt_has_no_event_rows_ids_or_base64():
    text = P.SYSTEM + P.build_user_text(ITEM)
    for bad in ("ev_att_", "event_id", "seq_no", "mono_ms", "client_ts", "question_entered", "base64", "/9j/"):
        assert bad not in text
    assert all(i in text for i in IDS)
    assert count_text(text) < 1000                                  # fixed instructions + one question


def test_token_estimates_are_sane_and_monotonic():
    assert count_text("") == 0
    assert count_text("word " * 100) < count_text("word " * 200)
    assert image_tokens(2000, 3000) == image_tokens(1024, 1536)    # downscaled to the same box
    assert 900 < image_tokens(735, 985) < 1100


# ---- clients -----------------------------------------------------------------------------------
def req(subject="att_x:Q1", model="claude-haiku-5-5"):
    return AIRequest("ruling", subject, model, "SYS", "USER", [], 100)


def test_recorded_client_replays_and_reports_missing(tmp_path):
    r = req()
    p = fixture_path(r, tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"response": good()}))
    c = RecordedClient(tmp_path)
    out = c.complete_many([r, req("att_x:Q2")])
    assert json.loads(out[r.custom_id].text)["approach_id"] == "Q14_A2" and out[r.custom_id].estimated
    assert isinstance(out[req("att_x:Q2").custom_id], FixtureMissing)


def test_live_client_never_sends_temperature_and_uses_limiter(tmp_path):
    calls, acquired = [], []
    msg = SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(good()))],
                          usage=SimpleNamespace(input_tokens=11, output_tokens=7))
    sdk = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: calls.append(kw) or msg))
    c = LiveClient(sdk=sdk, limiter=SimpleNamespace(acquire=lambda: acquired.append(1)), fixtures_root=tmp_path)
    r = req()
    out = c.complete_many([r])
    assert "temperature" not in calls[0] and len(acquired) == 1
    assert out[r.custom_id].input_tokens == 11
    assert fixture_path(r, tmp_path).exists()                      # saved for recorded replay


def test_batch_client_submits_polls_and_maps_by_custom_id(tmp_path):
    a, b = req("att_x:Q1"), req("att_x:Q2")
    state = {"polls": 0}

    def result(r, text):
        m = SimpleNamespace(content=[SimpleNamespace(type="text", text=text)],
                            usage=SimpleNamespace(input_tokens=5, output_tokens=3))
        return SimpleNamespace(custom_id=r.custom_id, result=SimpleNamespace(type="succeeded", message=m))

    def retrieve(_id):
        state["polls"] += 1
        return SimpleNamespace(id="b1", processing_status="ended" if state["polls"] > 1 else "in_progress")

    sdk = SimpleNamespace(messages=SimpleNamespace(batches=SimpleNamespace(
        create=lambda requests: SimpleNamespace(id="b1", processing_status="in_progress"),
        retrieve=retrieve,
        results=lambda _id: iter([result(b, '{"n": 2}'), result(a, '{"n": 1}')])))) # reversed on purpose
    out = BatchClient(sdk=sdk, fixtures_root=tmp_path, poll_s=0).complete_many([a, b])
    assert json.loads(out[a.custom_id].text)["n"] == 1 and json.loads(out[b.custom_id].text)["n"] == 2
    assert state["polls"] == 2 and out[a.custom_id].mode == "batch"


def test_batch_is_half_price():
    live = ledger.cost_usd("claude-haiku-5-5", "live", 1_000_000, 1_000_000)
    assert live == 0.6 and ledger.cost_usd("claude-haiku-5-5", "batch", 1_000_000, 1_000_000) == 0.3


# ---- Redis / Postgres --------------------------------------------------------------------------
@pytest.fixture
def redis_c():
    import redis as r
    from mindmap.common import redis as rc
    c = rc.client()
    try:
        c.ping()
    except r.exceptions.ConnectionError:
        pytest.skip("Redis not running")
    return c


def test_token_bucket_limits_rate(redis_c):
    from mindmap.ai.ratelimit import TokenBucket
    name = f"test-{time.time()}"
    tb = TokenBucket(name, rate_per_s=20, burst=3, client=redis_c)
    t0 = time.time()
    for _ in range(7):                       # 3 free from the burst, 4 more at 20/s = ~0.2s
        tb.acquire()
    assert 0.15 <= time.time() - t0 < 1.0
    redis_c.delete(f"ratelimit:{name}")


def test_per_key_lock_is_exclusive(redis_c):
    lock = cache.KeyLock(redis_c)
    k = ("s", "ruling", f"h{time.time()}", "v1")
    t = lock.try_lock(*k)
    assert t and lock.try_lock(*k) is None
    lock.release(*k, t)
    assert lock.try_lock(*k)
    lock.release(*k, lock.r.get(lock._k(*k)))


@pytest.fixture
def con():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    yield c
    c.close()


def test_cache_roundtrip_and_key_isolation(con):
    h = cache.input_hash("a", "b")
    con.execute("DELETE FROM ai_cache WHERE subject='t:cache'")
    assert cache.get(con, "t:cache", "ruling", h, "v1") is None
    cache.put(con, "t:cache", "ruling", h, "v1", {"x": 1}, "m")
    assert cache.get(con, "t:cache", "ruling", h, "v1") == {"x": 1}
    assert cache.get(con, "t:cache", "ruling", h, "v2") is None                       # new prompt version
    assert cache.get(con, "t:cache", "ruling", cache.input_hash("a", "c"), "v1") is None   # new input
    con.execute("DELETE FROM ai_cache WHERE subject='t:cache'")
    con.commit()
