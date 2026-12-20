"""Lambda: one pipeline stage, invoked by Step Functions (see infra/aws/statemachine.py). Thin: logic is in mindmap/orchestrator/attempt_run.py.

event: {stage, test_id, attempt_ids?, provider: recorded|claude, track?: [attempt_id], students?, strategy_test?}
  plan      -> {"bundles": [[ids...], ...]}   all submitted attempts of the test cut into bundles of 100 (or exactly the given attempt)
  <stage>   -> run that stage for one bundle (or the whole test for the single-job barriers s2/s5)
  strategy  -> pre-exam strategy for the upcoming test
  finish    -> mark tracked attempts analysed
  fail      -> mark the running stage of tracked attempts failed (called from the state machine's Catch)
"""
from __future__ import annotations

import json
import time

from mindmap.ai.client import RecordedClient, get_client
from mindmap.common import db
from mindmap.orchestrator import attempt_run as run
from mindmap.orchestrator.bundles import split

BUNDLE = 100


AI_STAGES = {"s4_ruling", "l2_insight", "strategy"}


def _client(provider: str):
    """Only the three AI stages need a client. If the live one cannot be built, analysis still completes from recorded replies / templates."""
    if provider == "recorded":
        return RecordedClient()
    try:
        return get_client("live")
    except Exception as exc:                                   # noqa: BLE001
        print(json.dumps({"level": "error", "message": f"live AI unavailable, using recorded: {type(exc).__name__}: {exc}"[:300]}))
        return RecordedClient()


def _plan(event) -> dict:
    test, ids = event["test_id"], event.get("attempt_ids")
    with db.connect() as con:
        if test == "DM1":
            from mindmap.api import exam
            exam.ensure_baseline(con)                      # the demo test borrows its class numbers from GT3
            con.commit()
        if not ids:
            ids = [r[0] for r in con.execute("SELECT attempt_id FROM attempt WHERE test_id=%s AND status IN ('submitted','analysed') ORDER BY 1", (test,))]
    return {"test_id": test, "n_attempts": len(ids), "bundles": split(ids, BUNDLE)}


def _record(test, stage, bundle_ids, rows, secs):
    if not test or stage in ("plan", "strategy"):
        return
    with db.connect() as con:
        con.execute("INSERT INTO stage_run (test_id, stage, bundle, status, n_items, rows_written, seconds, finished_at) "
                    "VALUES (%s,%s,%s,'done',%s,%s,%s,now()) ON CONFLICT (test_id, stage, bundle) DO UPDATE SET "
                    "rows_written=EXCLUDED.rows_written, seconds=EXCLUDED.seconds, finished_at=now()",
                    (test, stage, abs(hash(tuple(bundle_ids or []))) % 100000, len(bundle_ids or []), rows or 0, secs))
        con.commit()


def handler(event, context=None):
    stage, test, track = event["stage"], event.get("test_id"), event.get("track") or []
    print(json.dumps({"level": "info", "stage": stage, "test": test, "bundle": len(event.get("attempt_ids") or []), "provider": event.get("provider")}))
    if stage == "plan":
        return _plan(event)
    if stage == "finish":
        for a in track:                                     # plan vs actual, when the attempt had a plan (coaching demo)
            note = run.check_plan_for(a)
            if note:
                run.set_status(a, "strategy", "done", run.detail("strategy", a) + "; " + note)
        with db.connect() as con:
            con.execute("UPDATE attempt SET status='analysed' WHERE attempt_id = ANY(%s)", (track,))
            con.commit()
        return {"finished": track}
    if stage == "fail":
        err = (event.get("error") or {}).get("Cause") or (event.get("error") or {}).get("Error") or "failed"
        with db.connect() as con:
            con.execute("UPDATE analysis_progress SET status='failed', detail=%s, updated_at=now() WHERE attempt_id = ANY(%s) AND status='running'",
                        (str(err)[:300], track))
            con.commit()
        return {"failed": True}
    for a in track:
        run.set_status(a, stage, "running")
    t0, ids = time.time(), event.get("attempt_ids") or []
    client = _client(event.get("provider", "recorded")) if stage in AI_STAGES else None
    if stage == "strategy":
        run.strategy_run.run(event.get("strategy_test") or run.UPCOMING, students=event.get("students"), client=client)
        rows = None
    else:
        rows = run.run_stage(stage, test, ids, client=client)
    _record(test, stage, ids, rows, time.time() - t0)
    for a in track:
        d = run.detail(stage, a)
        run.set_status(a, stage, "skipped" if stage == "s4_ruling" and "no AI reply" in d else "done", d)
    return {"stage": stage, "rows": rows, "seconds": round(time.time() - t0, 1)}
