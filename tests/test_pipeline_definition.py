"""The Step Functions definition (infra/aws/statemachine.py) and the stage Lambda, tested without AWS."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("statemachine", ROOT / "infra/aws/statemachine.py")
sm = importlib.util.module_from_spec(spec); spec.loader.exec_module(sm)
ARN = "arn:aws:lambda:ap-south-1:1:function:mindmap-stage"


def test_pipeline_order_matches_the_orchestrator_and_the_design():
    from mindmap.orchestrator.stages import STAGES
    d = sm.build(ARN)
    inner = d["States"]["Run tests in order"]["ItemProcessor"]["States"]
    order, cur = [], "Plan bundles"
    while cur:
        order.append(cur)
        cur = inner[cur].get("Next")
    assert order == ["Plan bundles", "S1 facts", "S2 class stats (barrier)", "S3 triage", "S4 AI ruling", "S5 approach timing (barrier)",
                     "S6 question cards", "Layer 2 summary", "Layer 2 AI insight", "Layer 3 profile", "Mark analysed"]
    assert [st for _, st, _ in sm.PER_TEST] == [s.name for s in STAGES]


def test_barriers_are_single_tasks_and_bundles_are_maps_of_100():
    inner = sm.build(ARN)["States"]["Run tests in order"]["ItemProcessor"]["States"]
    assert inner["S2 class stats (barrier)"]["Type"] == "Task" and inner["S5 approach timing (barrier)"]["Type"] == "Task"
    for n in ("S1 facts", "S3 triage", "S4 AI ruling", "S6 question cards", "Layer 2 summary", "Layer 2 AI insight", "Layer 3 profile"):
        assert inner[n]["Type"] == "Map" and inner[n]["ItemsPath"] == "$.plan.bundles" and inner[n]["MaxConcurrency"] <= 3
    from handlers.stage import BUNDLE
    assert BUNDLE == 100


def test_tests_run_one_at_a_time_and_failures_are_marked():
    d = sm.build(ARN)["States"]
    assert d["Run tests in order"]["MaxConcurrency"] == 1                       # a student's tests must be applied in order
    assert d["Run tests in order"]["Catch"][0]["Next"] == "Mark failed" and d["Mark failed"]["Next"] == "Failed"
    assert d["Strategy wanted?"]["Choices"][0]["Next"] == "Pre-exam strategy"
    json.dumps(d)                                                                 # serialisable


def test_every_task_retries_throttling_and_has_a_timeout():
    def tasks(states):
        for s in states.values():
            if s["Type"] == "Task":
                yield s
            if s["Type"] == "Map":
                yield from tasks(s["ItemProcessor"]["States"])
    ts = list(tasks(sm.build(ARN)["States"]))
    assert len(ts) >= 14
    for t in ts:
        if "Retry" in t:
            assert "Lambda.TooManyRequestsException" in t["Retry"][0]["ErrorEquals"]
        assert t["TimeoutSeconds"] == 300


@pytest.fixture
def pg():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except (psycopg.OperationalError, RuntimeError):
        pytest.skip("local Postgres not running")
    if not c.execute("SELECT 1 FROM question_fact LIMIT 1").fetchone():
        pytest.skip("run the pipeline first")
    c.close()


def test_stage_handler_is_idempotent_on_processed_data(pg):
    """Plan GT1, then run S1 -> S3 -> S6 -> summary for the 3 persona attempts through the Lambda handler: row counts must not change."""
    from handlers import stage
    from mindmap.common import db

    def counts():
        with db.connect() as c:
            return c.execute("SELECT (SELECT count(*) FROM question_fact), (SELECT count(*) FROM triage), (SELECT count(*) FROM question_card), "
                             "(SELECT count(*) FROM test_summary), (SELECT count(*) FROM ai_ruling)").fetchone()
    plan = stage.handler({"stage": "plan", "test_id": "GT1"})
    assert plan["n_attempts"] == 203 and [len(b) for b in plan["bundles"]] == [100, 100, 3]
    ids = ["att_8812", "att_8912", "att_9012"]
    before = counts()
    for st in ("s1_facts", "s3_triage", "s4_ruling", "s6_cards", "l2_summary"):
        r = stage.handler({"stage": st, "test_id": "GT1", "attempt_ids": ids, "provider": "recorded", "track": []})
        assert r["stage"] == st
    assert counts() == before


def test_plan_for_a_single_attempt_is_exactly_that_attempt(pg):
    from handlers import stage
    assert stage.handler({"stage": "plan", "test_id": "GT1", "attempt_ids": ["att_8812"]})["bundles"] == [["att_8812"]]


def test_failed_stage_marks_progress_failed(pg):
    from handlers import stage
    from mindmap.common import db
    from mindmap.orchestrator import attempt_run as run
    with db.connect() as c:
        a = c.execute("SELECT attempt_id FROM attempt WHERE attempt_id='att_8812'").fetchone()[0]
    run.init(a)
    run.set_status(a, "s3_triage", "running")
    stage.handler({"stage": "fail", "track": [a], "error": {"Cause": "boom"}})
    p = run.progress(a)
    assert p["failed"] and next(s for s in p["stages"] if s["stage"] == "s3_triage")["detail"] == "boom"
    with db.connect() as c:
        c.execute("DELETE FROM analysis_progress WHERE attempt_id=%s", (a,)); c.commit()


def test_a_broken_live_client_does_not_fail_non_ai_stages_or_the_ai_stages(monkeypatch, pg):
    """The reviewer's analysis once died in S1 because the Anthropic SDK failed to import on Lambda. It must not happen again."""
    from handlers import stage
    from mindmap.ai.client import RecordedClient

    def boom(*a, **k):
        raise RuntimeError("No package metadata was found for httpx2")
    monkeypatch.setattr(stage, "get_client", boom)
    seen = []
    monkeypatch.setattr(stage.run, "run_stage", lambda st, test, ids, client=None: seen.append((st, client)) or 1)
    stage.handler({"stage": "s1_facts", "test_id": "GT1", "attempt_ids": ["att_8812"], "provider": "claude", "track": []})
    stage.handler({"stage": "s4_ruling", "test_id": "GT1", "attempt_ids": ["att_8812"], "provider": "claude", "track": []})
    assert seen[0] == ("s1_facts", None)                              # non-AI stages never build a client
    assert seen[1][0] == "s4_ruling" and isinstance(seen[1][1], RecordedClient)     # AI stage degrades to recorded


def test_template_fallbacks_are_never_written_to_the_ai_cache():
    import inspect
    from mindmap.memory import layer2_insight
    from mindmap.strategy import run as strategy_run
    for fn in (layer2_insight.run_bundle, strategy_run.run):
        src = inspect.getsource(fn)
        assert '!= "template"' in src and src.index('!= "template"') < src.index("cache.put")
