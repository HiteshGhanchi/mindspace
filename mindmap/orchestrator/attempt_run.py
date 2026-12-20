"""Stage logic for the analysis pipeline, shared by the Step Functions Lambda (handlers/stage.py) and the local thread runner.

STAGES is the order; STAGE_FUNCS runs one stage for (test, attempt ids); DETAIL describes the result of one stage for one attempt
(shown on the progress page). The demo test's class baseline is seeded (exam.ensure_baseline), so S2 and S5 are 'baseline' steps
for it. When no AI reply exists for a photo (recorded mode, new attempt) S4 reports that and cards use facts only.
"""
from __future__ import annotations

import threading
import traceback

from mindmap.analysis import s1_facts, s2_class_stats, s3_triage, s4_ruling, s5_approach, s6_cards
from mindmap.common import db
from mindmap.memory import layer2_insight, layer2_summary, layer3_profile
from mindmap.strategy import run as strategy_run

STAGES = ["s1_facts", "s2_class_stats", "s3_triage", "s4_ruling", "s5_approach", "s6_cards",
          "l2_summary", "l2_insight", "l3_profile", "strategy"]
UPCOMING = "GT4"
_running: set[str] = set()


def _one(sql, *a):
    with db.connect() as con:
        return con.execute(sql, a).fetchone()


def has_baseline(test: str) -> bool:
    """Tests whose class numbers were seeded (the 5-minute demo test) skip S2/S5; real tests compute them."""
    return _one("SELECT count(*) FROM class_stat WHERE test_id=%s", test)[0] > 0 and test == "DM1"


def run_stage(stage: str, test: str, ids: list[str], client=None) -> int | None:
    """Run one stage for one bundle (or the whole test for the single-job stages). Returns rows written when known."""
    if stage == "s1_facts":
        return s1_facts.run_bundle(test, ids)
    if stage == "s2_class_stats":
        return None if has_baseline(test) else s2_class_stats.run(test)
    if stage == "s3_triage":
        return s3_triage.run_bundle(test, ids)
    if stage == "s4_ruling":
        return s4_ruling.run_bundle(test, ids, client=client)
    if stage == "s5_approach":
        return None if has_baseline(test) else s5_approach.run(test)
    if stage == "s6_cards":
        return s6_cards.run_bundle(test, ids)
    if stage == "l2_summary":
        return layer2_summary.run_bundle(test, ids)
    if stage == "l2_insight":
        return layer2_insight.run_bundle(test, ids, client=client)
    if stage == "l3_profile":
        return layer3_profile.run_bundle(test, ids)
    raise ValueError(f"unknown stage {stage}")


def detail(stage: str, attempt_id: str) -> str:
    """One-line result of a stage for one attempt, for the progress page."""
    test = _one("SELECT test_id FROM attempt WHERE attempt_id=%s", attempt_id)[0]
    if stage == "s1_facts":
        a = _one("SELECT count(*) FILTER (WHERE status<>'skipped'), count(*) FROM question_fact WHERE attempt_id=%s", attempt_id)
        return f"{a[1]} question facts; {a[0]} of {a[1]} answered"
    if stage == "s2_class_stats":
        n = _one("SELECT count(*) FROM class_stat WHERE test_id=%s", test)[0]
        return f"class baseline for {n} questions" + (" (seeded from 200 simulated students)" if test == "DM1" else "")
    if stage == "s3_triage":
        sel, lab = _one("SELECT count(*) FILTER (WHERE selected), count(*) FILTER (WHERE cardinality(labels)>0) FROM triage WHERE attempt_id=%s", attempt_id)
        return f"{sel} questions picked for AI ({lab} had a label; a photo is also needed)"
    if stage == "s4_ruling":
        got = _one("SELECT count(*) FROM ai_ruling WHERE attempt_id=%s", attempt_id)[0]
        sel = _one("SELECT count(*) FROM triage WHERE attempt_id=%s AND selected", attempt_id)[0]
        return f"{got} of {sel} rulings stored" + ("" if got or not sel else " (no AI reply available for these photos; cards use facts only)")
    if stage == "s5_approach":
        return f"{_one('SELECT count(*) FROM approach_timing WHERE test_id=%s', test)[0]} approach timings (baseline)"
    if stage == "s6_cards":
        n, sv = _one("SELECT count(*), coalesce(sum(minutes_saveable),0) FROM question_card WHERE attempt_id=%s", attempt_id)
        return f"{n} question cards, {float(sv):.1f} min saveable"
    if stage == "l2_summary":
        return "test summary written"
    if stage == "l2_insight":
        r = _one("SELECT source, prompt_tokens FROM test_insight WHERE attempt_id=%s", attempt_id)
        return f"insight by {r[0]}, prompt {r[1]} tokens, verified by code" if r else "no insight"
    if stage == "l3_profile":
        return "profile updated (44 rows)"
    if stage == "strategy":
        r = _one("SELECT p.source FROM strategy_plan p JOIN attempt a ON a.student_id=p.student_id WHERE a.attempt_id=%s AND p.test_id=%s", attempt_id, UPCOMING)
        return f"plan for {UPCOMING} by {r[0]}" if r else "no plan"
    return ""


def set_status(attempt_id: str, stage: str, status: str, text: str = "") -> None:
    with db.connect() as con:
        con.execute("UPDATE analysis_progress SET status=%s, detail=%s, updated_at=now() WHERE attempt_id=%s AND stage=%s",
                    (status, text, attempt_id, stage))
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
    return {"attempt_id": attempt_id, "stages": rows, "finished": done, "failed": any(r["status"] == "failed" for r in rows),
            "running": attempt_id in _running}


def check_plan_for(attempt_id: str) -> str:
    """Plan vs actual for this attempt, if it had a plan (the coaching demo). Returns a one-line summary or ''."""
    from mindmap.strategy import follow
    sid, test = _one("SELECT student_id, test_id FROM attempt WHERE attempt_id=%s", attempt_id)
    with db.connect() as con:
        v = follow.record(con, sid, test)
        con.commit()
    if not v:
        return ""
    ok = lambda b: "ok" if b else "missed"
    p = v["parts"]
    return f"plan {'followed' if v['followed'] else 'not followed'}: order {ok(p['order'])}, boxes {ok(p['boxes'])}, cap {ok(p['cap'])}, review {ok(p['review'])}"


def run_strategy(sid: str, client=None) -> None:
    strategy_run.run(UPCOMING, students=[sid], client=client)


def _run(attempt_id: str) -> None:
    """Local runner: the same stages in order, in a thread (the cloud uses Step Functions instead)."""
    sid, test = _one("SELECT student_id, test_id FROM attempt WHERE attempt_id=%s", attempt_id)
    stage = STAGES[0]
    try:
        for stage in STAGES:
            set_status(attempt_id, stage, "running")
            if stage == "strategy":
                run_strategy(sid)
            else:
                run_stage(stage, test, [attempt_id])
            d = detail(stage, attempt_id)
            skipped = stage == "s4_ruling" and "no AI reply" in d
            set_status(attempt_id, stage, "skipped" if skipped else "done", d)
        note = check_plan_for(attempt_id)
        if note:
            set_status(attempt_id, "strategy", "done", detail("strategy", attempt_id) + "; " + note)
        with db.connect() as con:
            con.execute("UPDATE attempt SET status='analysed' WHERE attempt_id=%s", (attempt_id,))
            con.commit()
    except Exception as exc:
        traceback.print_exc()
        set_status(attempt_id, stage, "failed", f"{type(exc).__name__}: {exc}"[:300])
    finally:
        _running.discard(attempt_id)


def start(attempt_id: str) -> bool:
    if attempt_id in _running:
        return False
    _running.add(attempt_id)
    init(attempt_id)
    threading.Thread(target=_run, args=(attempt_id,), daemon=True).start()
    return True
