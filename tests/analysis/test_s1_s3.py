"""M5 guards: pure fact/triage logic, plus a DB check that S1 agrees with the simulator's ground truth."""
import json
from pathlib import Path

import pytest

from mindmap.analysis.s1_facts import compute_facts
from mindmap.analysis.s3_triage import classify

KEYS = {"Q1": "A", "Q2": "B", "Q3": "C"}


def ev(typ, q=None, t=0, **payload):
    return {"type": typ, "question_id": q, "mono_ms": t * 1000, "payload": payload}


def facts(events):
    return {f["question_id"]: f for f in compute_facts(events, KEYS)}


def test_time_sums_across_visits_and_skips_unvisited():
    f = facts([ev("question_entered", "Q1", 0), ev("question_left", "Q1", 30),
               ev("question_entered", "Q2", 30), ev("question_left", "Q2", 40),
               ev("question_entered", "Q1", 40), ev("answer_set", "Q1", 50, answer="A"),
               ev("question_left", "Q1", 70), ev("attempt_submitted", None, 80)])
    assert f["Q1"]["time_sec"] == 60 and f["Q1"]["visits"] == 2 and f["Q1"]["status"] == "correct"
    assert f["Q2"]["status"] == "skipped" and f["Q2"]["visits"] == 1
    assert f["Q3"]["time_sec"] == 0 and f["Q3"]["visits"] == 0 and f["Q3"]["visit_order"] is None
    assert [f[q]["visit_order"] for q in ("Q1", "Q2")] == [1, 2]


def test_right_to_wrong_and_wrong_to_right():
    f = facts([ev("question_entered", "Q1", 0), ev("answer_set", "Q1", 5, answer="A"),
               ev("answer_set", "Q1", 9, answer="D"), ev("question_left", "Q1", 10),
               ev("question_entered", "Q2", 10), ev("answer_set", "Q2", 15, answer="D"),
               ev("answer_set", "Q2", 19, answer="B"), ev("question_left", "Q2", 20)])
    assert (f["Q1"]["status"], f["Q1"]["answer_changes"], f["Q1"]["change_direction"]) == ("wrong", 1, "right_to_wrong")
    assert (f["Q2"]["status"], f["Q2"]["change_direction"]) == ("correct", "wrong_to_right")


def test_cleared_answer_is_not_a_change_and_leaves_question_skipped():
    f = facts([ev("question_entered", "Q1", 0), ev("answer_set", "Q1", 3, answer="D"),
               ev("answer_cleared", "Q1", 6), ev("question_left", "Q1", 10)])
    assert f["Q1"]["status"] == "skipped" and f["Q1"]["answer_changes"] == 0


def test_open_visit_is_closed_at_submit():
    f = facts([ev("question_entered", "Q1", 0), ev("attempt_submitted", None, 25)])
    assert f["Q1"]["time_sec"] == 25


def fact(**k):
    return {"time_sec": 100, "status": "correct", "change_direction": "none", **k}


def test_triage_labels_and_selection():
    assert classify(fact(), 100, True)["labels"] == []
    slow = classify(fact(time_sec=150), 100, True)
    assert slow["labels"] == ["slow_correct"] and slow["speed_bucket"] == "slow" and slow["selected"]
    assert classify(fact(time_sec=149), 100, True)["labels"] == []            # r < 1.5
    assert classify(fact(status="wrong", time_sec=50), 100, True)["speed_bucket"] == "fast"
    r2w = classify(fact(status="wrong", change_direction="right_to_wrong"), 100, True)
    assert r2w["labels"] == ["wrong", "right_to_wrong"]
    skip = classify(fact(status="skipped", time_sec=121), 100, False)
    assert skip["labels"] == ["long_skip"] and not skip["selected"]           # label but no photo
    assert classify(fact(status="skipped", time_sec=119), 100, True)["labels"] == []


@pytest.fixture
def con():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    if not c.execute("SELECT 1 FROM question_fact LIMIT 1").fetchone():
        pytest.skip("run `make analyze` first")
    yield c
    c.close()


def test_s1_matches_simulator_ground_truth(con):
    truth = json.loads((Path(__file__).resolve().parents[2] / "seed" / "out" / "truth" / "persona_truth.json").read_text())
    checked = 0
    for aid, rec in truth.items():
        rows = {q: (t, st) for q, t, st in con.execute(
            "SELECT question_id, time_sec, status FROM question_fact WHERE attempt_id=%s", (aid,))}
        for q, tr in rec["questions"].items():
            want = "skipped" if tr["answer"] is None else ("correct" if tr["correct"] else "wrong")
            assert rows[q] == (tr["time_s"], want), (aid, q, rows[q], tr)
            checked += 1
    assert checked > 250


def test_web_app_answer_payload_value_and_prev_is_understood():
    f = facts([ev("question_entered", "Q1", 0), ev("answer_set", "Q1", 3, value="A"),
               ev("answer_set", "Q1", 6, value="D", prev="A"), ev("question_left", "Q1", 9)])
    assert f["Q1"]["status"] == "wrong" and f["Q1"]["answer_changes"] == 1 and f["Q1"]["change_direction"] == "right_to_wrong"
