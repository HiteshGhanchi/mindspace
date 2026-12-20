"""Plan-vs-actual on the DEPLOYED system:  ENV=cloud AWS_PROFILE=mindmap python -m scripts.plan_demo

A scripted student takes the 5-minute demo test WITH the sample coaching plan (Maths, Physics, Chemistry; cap about 22 s per
question) and follows it only partly: right order, inside every time box, enough time left at the end, but 45-70 s on the two
Maths questions. Then: chunks -> S3 -> Lambda -> Neon, analysis through Step Functions (recorded AI, no Claude spend), and the
read API shows the verdict. Cleans nothing up: the attempt stays visible in Neon as 'Plan demo'."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import time

import boto3
import httpx

from mindmap.common import db
from mindmap.common.settings import ROOT

ENV = dict(l.strip().split("=", 1) for l in (ROOT / "infra/aws/outputs.env").read_text().splitlines() if "=" in l)
API, SM = ENV["API_BASE"], ENV["STATE_MACHINE_ARN"]
# (question, seconds spent, answer)
SCRIPT = [("Q3", 70, "B"), ("Q4", 45, "A"), ("Q1", 25, "B"), ("Q2", 20, "50"), ("Q5", 18, "2"), ("Q6", 17, "B")]


def post(path, body):
    r = httpx.post(API + path, json=body, timeout=60); r.raise_for_status(); return r.json()


def events(aid):
    base, t, seq, out = dt.datetime(2026, 12, 21, 9, 0, 0), 0.0, 0, []

    def ev(type_, q=None, payload=None):
        nonlocal seq
        seq += 1
        out.append({"event_id": f"ev_{aid}_{seq:04d}", "attempt_id": aid, "seq_no": seq, "client_ts": (base + dt.timedelta(seconds=t)).isoformat() + "Z",
                    "mono_ms": int(t * 1000), "type": type_, "question_id": q, "payload": payload or {}})
    ev("attempt_started", payload={"device": "script"})
    for q, secs, ans in SCRIPT:
        ev("question_entered", q); ev("answer_set", q, {"value": ans}); t += secs; ev("question_left", q)
    t += 2; ev("attempt_submitted", payload={"answered": len(SCRIPT), "auto": False})
    return out


def main() -> None:
    s = post("/api/exam/start", {"name": "Plan demo", "coach": True})
    aid, sid = s["attempt_id"], s["student_id"]
    plan = s["plan"]
    print("attempt", aid, "| plan:", plan["section_order"], "boxes", plan["time_box_min"], "cap", plan["per_question_cap_min"], "min, review", plan["review_min"], "min")
    ev = events(aid)
    for no, (lo, hi) in enumerate([(1, 8), (9, len(ev))], 1):
        c = {"attempt_id": aid, "tenant_id": "001", "test_id": "DM1", "chunk_no": no, "seq_from": lo, "seq_to": hi, "events": ev[lo - 1:hi]}
        link = post("/v1/upload-link", {"attempt_id": aid, "seq_from": lo, "seq_to": hi})
        httpx.put(link["url"], content=gzip.compress(json.dumps(c).encode()), timeout=60).raise_for_status()
    t0 = time.time()
    with db.connect() as con:
        while time.time() - t0 < 180:
            con.commit()
            if con.execute("SELECT count(*) FROM attempt_event WHERE attempt_id=%s", (aid,)).fetchone()[0] == len(ev):
                break
            time.sleep(3)
        print(f"{len(ev)} events in Neon after {time.time() - t0:.0f}s")
        con.execute("DELETE FROM analysis_progress WHERE attempt_id=%s", (aid,)); con.commit()
    from mindmap.orchestrator import attempt_run
    attempt_run.init(aid)
    ex = boto3.client("stepfunctions").start_execution(stateMachineArn=SM, name=f"{aid}-{int(time.time())}", input=json.dumps(
        {"tests": ["DM1"], "attempt_ids": [aid], "students": [sid], "strategy_test": "GT4", "provider": "recorded"}))["executionArn"]
    print("execution", ex.split(":")[-1])
    t0 = time.time()
    while time.time() - t0 < 300:
        p = httpx.get(f"{API}/api/exam/{aid}/progress", timeout=60).json()
        if p["finished"] or p["failed"]:
            break
        time.sleep(4)
    print(f"analysis finished={p['finished']} failed={p['failed']} in {time.time() - t0:.0f}s")
    for st in p["stages"]:
        print(f"   {st['status']:8} {st['stage']:15} {st['detail']}")
    a = httpx.get(f"{API}/api/attempt/{aid}", timeout=60).json()
    print("\nplan_check:", json.dumps(a["plan_check"], indent=1))


if __name__ == "__main__":
    main()
