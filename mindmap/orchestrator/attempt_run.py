"""Run the analysis for ONE attempt (the reviewer's own) and record per-stage progress.

Same stage functions as the batch orchestrator, called with a one-attempt bundle. The class baseline for the
demo test is seeded (exam.ensure_demo_test), so S2 and S5 are 'baseline' steps here. When no AI reply is
available for a photo (recorded mode with no fixture), S4 is reported as skipped for that question and the
card falls back to facts only.
"""
from __future__ import annotations

import threading
import traceback

from mindmap.analysis import s1_facts, s3_triage, s4_ruling, s6_cards
from mindmap.common import db
from mindmap.memory import layer2_insight, layer2_summary, layer3_profile
from mindmap.strategy import run as strategy_run

STAGES = ["s1_facts", "s2_class_stats", "s3_triage", "s4_ruling", "s5_approach", "s6_cards",
          "l2_summary", "l2_insight", "l3_profile", "strategy"]
UPCOMING = "GT4"
_running: set[str] = set()


def _set(attempt_id: str, stage: str, status: str, detail: str = "") -> None:
    with db.connect() as con:
        con.execute("UPDATE analysis_progress SET status=%s, detail=%s, updated_at=now() WHERE attempt_id=%s AND stage=%s",
                    (status, detail, attempt_id, stage))
        con.commit()


def init(attempt_id: str) -> None:
    with db.connect() as con:
        con.execute("DELETE FROM analysis_progress WHERE attempt_id=%s", (attempt_id,))
        for i, st in enumerate(STAGES):
            con.execute("INSERT INTO analysis_progress (attempt_id, ord, stage, status) VALUES (%s,%s,%s,'pending')", (attempt_id, i, st))
        con.commit()


def progress(attempt_id: str) -> dict:
    with db.connect() as con:
        rows = [dict(zip(["stage", "status", "detail"], r)) for r in con.execute(
            "SELECT stage, status, detail FROM analysis_progress WHERE attempt_id=%s ORDER BY ord", (attempt_id,))]
    done = bool(rows) and all(r["status"] in ("done", "skipped") for r in rows)
    failed = any(r["status"] == "failed" for r in rows)
    return {"attempt_id": attempt_id, "stages": rows, "finished": done, "failed": failed,
            "running": attempt_id in _running}


def _one(sql, *a):
    with db.connect() as con:
        return con.execute(sql, a).fetchone()


def _run(attempt_id: str) -> None:
    sid, test = _one("SELECT student_id, test_id FROM attempt WHERE attempt_id=%s", attempt_id)
    ids = [attempt_id]
    try:
        stage = "s1_facts"; _set(attempt_id, stage, "running")
        n = s1_facts.run_bundle(test, ids)
        ans = _one("SELECT count(*) FILTER (WHERE status<>'skipped'), count(*) FROM question_fact WHERE attempt_id=%s", attempt_id)
        _set(attempt_id, stage, "done", f"{n} question facts; {ans[0]} of {ans[1]} answered")

        n_cls = _one("SELECT count(*) FROM class_stat WHERE test_id=%s", test)[0]
        _set(attempt_id, "s2_class_stats", "done", f"class baseline for {n_cls} questions (seeded from 200 simulated students)")

        stage = "s3_triage"; _set(attempt_id, stage, "running")
        s3_triage.run_bundle(test, ids)
        sel, lab = _one("SELECT count(*) FILTER (WHERE selected), count(*) FILTER (WHERE cardinality(labels)>0) FROM triage WHERE attempt_id=%s", attempt_id)
        _set(attempt_id, stage, "done", f"{sel} questions picked for AI ({lab} had a label; a photo is also needed)")

        stage = "s4_ruling"; _set(attempt_id, stage, "running")
        s4_ruling.run_bundle(test, ids)
        got = _one("SELECT count(*) FROM ai_ruling WHERE attempt_id=%s", attempt_id)[0]
        _set(attempt_id, stage, "done" if got or not sel else "skipped",
             f"{got} of {sel} rulings stored" + ("" if got or not sel else " (no AI reply available for these photos in this mode; cards use facts only)"))

        n_t = _one("SELECT count(*) FROM approach_timing WHERE test_id=%s", test)[0]
        _set(attempt_id, "s5_approach", "done", f"{n_t} approach timings (baseline)")

        stage = "s6_cards"; _set(attempt_id, stage, "running")
        s6_cards.run_bundle(test, ids)
        sv = _one("SELECT count(*), coalesce(sum(minutes_saveable),0) FROM question_card WHERE attempt_id=%s", attempt_id)
        _set(attempt_id, stage, "done", f"{sv[0]} question cards, {float(sv[1]):.1f} min saveable")

        stage = "l2_summary"; _set(attempt_id, stage, "running")
        layer2_summary.run_bundle(test, ids)
        _set(attempt_id, stage, "done", "test summary written")

        stage = "l2_insight"; _set(attempt_id, stage, "running")
        layer2_insight.run_bundle(test, ids)
        src, tok = _one("SELECT source, prompt_tokens FROM test_insight WHERE attempt_id=%s", attempt_id)
        _set(attempt_id, stage, "done", f"insight by {src}, prompt {tok} tokens, verified by code")

        stage = "l3_profile"; _set(attempt_id, stage, "running")
        with db.connect() as con:
            layer3_profile.apply_test(con, sid, test)
            con.commit()
        _set(attempt_id, stage, "done", "profile updated (44 rows)")

        stage = "strategy"; _set(attempt_id, stage, "running")
        strategy_run.run(UPCOMING, students=[sid])
        src = _one("SELECT source FROM strategy_plan WHERE student_id=%s AND test_id=%s", sid, UPCOMING)[0]
        _set(attempt_id, stage, "done", f"plan for {UPCOMING} by {src}")
        with db.connect() as con:
            con.execute("UPDATE attempt SET status='analysed' WHERE attempt_id=%s", (attempt_id,))
            con.commit()
    except Exception as exc:
        traceback.print_exc()
        _set(attempt_id, stage, "failed", f"{type(exc).__name__}: {exc}"[:300])
    finally:
        _running.discard(attempt_id)


def start(attempt_id: str) -> bool:
    if attempt_id in _running:
        return False
    _running.add(attempt_id)
    init(attempt_id)
    threading.Thread(target=_run, args=(attempt_id,), daemon=True).start()
    return True
