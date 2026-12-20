"""Exam-app API: start an attempt, hand out pre-signed upload links, show what the server stored.

Thin layer over mindmap/ingestion and Postgres. The browser never holds S3 credentials.
"""
from __future__ import annotations

import secrets

from psycopg.types.json import Jsonb

import yaml
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from mindmap.common import db, s3
from mindmap.common.settings import ROOT
from mindmap.ingestion.models import chunk_key

router = APIRouter()


def demo_config() -> dict:
    return yaml.safe_load((ROOT / "config" / "demo_test.yaml").read_text())


def public_config(cfg: dict) -> dict:
    """Questions without the answer key (the key stays on the server)."""
    return {**cfg, "questions": [{k: v for k, v in q.items() if k != "answer"} for q in cfg["questions"]]}


def ensure_demo_test(con) -> None:
    from seed.catalog import APPROACHES
    cfg = demo_config()
    con.execute("INSERT INTO tenant VALUES ('001','Demo Academy') ON CONFLICT DO NOTHING")
    con.execute("INSERT INTO test (test_id, tenant_id, name, kind, status, seq, duration_min) VALUES (%s,'001',%s,'mock','upcoming',9,%s) "
                "ON CONFLICT (test_id) DO UPDATE SET duration_min=EXCLUDED.duration_min", (cfg["test_id"], cfg["name"], cfg["duration_min"]))
    for q in cfg["questions"]:
        con.execute("INSERT INTO question (test_id, question_id, section, qtype, answer_key, concept, difficulty, stem) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (cfg["test_id"], q["id"], q["section"], q["type"], q["answer"], q["concept"], q["difficulty"], q["text"]))
        a1, a2, a3, steps = APPROACHES[q["concept"]]
        for suf, lab in (("A1", a1), ("A2", a2), ("A3", a3), ("OTHER", "other method")):
            con.execute("INSERT INTO approach VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (cfg["test_id"], q["id"], f"{q['id']}_{suf}", lab, suf == "A1", __import__("json").dumps(steps if suf == "A1" else [])))


# demo question -> the GT3 question with the same concept, whose class numbers become the demo baseline
def ensure_baseline(con) -> None:
    cfg = demo_config()
    for q in cfg["questions"]:
        src = con.execute("SELECT question_id FROM question WHERE test_id='GT3' AND concept=%s LIMIT 1", (q["concept"],)).fetchone()
        if not src:
            continue
        sq = src[0]
        con.execute("INSERT INTO class_stat SELECT %s, %s, n_attempts, pct_correct, median_time_correct_s FROM class_stat "
                    "WHERE test_id='GT3' AND question_id=%s ON CONFLICT DO NOTHING", (cfg["test_id"], q["id"], sq))
        for suf in ("A1", "A2", "A3", "OTHER"):
            con.execute("INSERT INTO approach_timing SELECT %s, %s, %s, n_correct, median_time_s FROM approach_timing "
                        "WHERE test_id='GT3' AND approach_id=%s ON CONFLICT DO NOTHING",
                        (cfg["test_id"], q["id"], f"{q['id']}_{suf}", f"{sq}_{suf}"))


def sample_plan(con, cfg) -> dict | None:
    """Aarav's GT4 plan scaled to the demo test length, used for the in-exam coaching demo."""
    row = con.execute("SELECT chosen FROM strategy_plan WHERE student_id='s_1042' AND test_id='GT4'").fetchone()
    if not row:
        return None
    ch, k = row[0], cfg["duration_min"] / 60
    review = round(5 * k, 2) if ch["endgame"] == "review5" else 0
    boxes = {s_: round(v * k, 2) for s_, v in ch["time_box_min"].items()}
    return {"section_order": ch["section_order"], "time_box_min": boxes, "boxes_min": boxes, "endgame": ch["endgame"],
            "per_question_cap_min": round(ch["per_question_cap_min"] * k, 2), "review_min": review,
            "rules": ch["rules"], "note": "Sample plan: Aarav's GT4 plan scaled to this 5-minute test."}


@router.get("/api/exam/config")
def exam_config() -> dict:
    return public_config(demo_config())


class StartReq(BaseModel):
    name: str = "Reviewer"
    coach: bool = False


@router.post("/api/exam/start")
def start(req: StartReq) -> dict:
    cfg = demo_config()
    sid, aid = f"s_new_{secrets.token_hex(3)}", f"att_new_{secrets.token_hex(4)}"
    with db.connect() as con:
        ensure_demo_test(con)
        con.execute("INSERT INTO student (student_id, tenant_id, name, persona, is_background) VALUES (%s,'001',%s,'new student',false)",
                    (sid, req.name[:40] or "Reviewer"))
        ensure_baseline(con)
        con.execute("INSERT INTO attempt (attempt_id, tenant_id, student_id, test_id) VALUES (%s,'001',%s,%s)", (aid, sid, cfg["test_id"]))
        plan = sample_plan(con, cfg) if req.coach else None
        if plan:
            con.execute("INSERT INTO strategy_plan (student_id, test_id, candidates, chosen, why, prompt_text, prompt_tokens, validation, source) "
                        "VALUES (%s,%s,'[]',%s,%s,'sample plan',0,'[]','sample')", (sid, cfg["test_id"], Jsonb(plan), plan["note"]))
        con.commit()
    return {"attempt_id": aid, "student_id": sid, "tenant_id": "001", "test_id": cfg["test_id"],
            "config": public_config(cfg), "plan": plan}



class LinkReq(BaseModel):
    attempt_id: str
    seq_from: int
    seq_to: int


@router.post("/v1/upload-link")
def upload_link(req: LinkReq) -> dict:
    with db.connect() as con:
        row = con.execute("SELECT tenant_id, test_id FROM attempt WHERE attempt_id=%s", (req.attempt_id,)).fetchone()
    if not row:
        raise HTTPException(404, "unknown attempt")
    key = chunk_key(row[0], row[1], req.attempt_id, req.seq_from, req.seq_to)
    return {"key": key, "url": s3.presign_put(key), "expires_in": 900}


@router.get("/api/exam/{attempt_id}/server")
def server_view(attempt_id: str, limit: int = 200) -> dict:
    """What the event writer has stored in Postgres for this attempt (the 'Server' tab)."""
    with db.connect() as con:
        if not con.execute("SELECT 1 FROM attempt WHERE attempt_id=%s", (attempt_id,)).fetchone():
            raise HTTPException(404, "unknown attempt")
        total = con.execute("SELECT count(*) FROM attempt_event WHERE attempt_id=%s", (attempt_id,)).fetchone()[0]
        status = con.execute("SELECT status FROM attempt WHERE attempt_id=%s", (attempt_id,)).fetchone()[0]
        chunks = [dict(zip(["chunk_no", "seq_from", "seq_to", "n_events", "s3_key", "received_at"], r)) for r in con.execute(
            "SELECT chunk_no, seq_from, seq_to, n_events, s3_key, received_at FROM telemetry_chunk WHERE attempt_id=%s ORDER BY chunk_no", (attempt_id,))]
        events = [dict(zip(["seq_no", "chunk_no", "type", "question_id", "mono_ms", "payload"], r)) for r in con.execute(
            "SELECT seq_no, chunk_no, type, question_id, mono_ms, payload FROM attempt_event WHERE attempt_id=%s ORDER BY seq_no DESC LIMIT %s",
            (attempt_id, limit))]
    return {"attempt_id": attempt_id, "status": status, "total_events": total, "chunks": chunks, "events": events}


# ---- the rest of the reviewer journey ---------------------------------------------------------------
import os

from fastapi import Header

from mindmap.api import queries as Q
from mindmap.ingestion import upload_api
from mindmap.orchestrator import attempt_run


def need_code(x_demo_code: str | None = Header(default=None)) -> None:
    """Endpoints that can trigger AI work require the demo access code (when DEMO_CODE is set)."""
    want = os.getenv("DEMO_CODE")
    if want and x_demo_code != want:
        raise HTTPException(401, "demo access code required")


class CodeReq(BaseModel):
    code: str = ""


@router.post("/api/auth")
def auth(req: CodeReq) -> dict:
    want = os.getenv("DEMO_CODE")
    if want and req.code != want:
        raise HTTPException(401, "wrong access code")
    return {"ok": True, "code_required": bool(want)}


@router.get("/api/students")
def students() -> dict:
    return Q.index()


@router.get("/api/exam/{attempt_id}/plan")
def plan(attempt_id: str) -> dict:
    with db.connect() as con:
        row = con.execute("SELECT p.chosen FROM strategy_plan p JOIN attempt a ON a.student_id=p.student_id AND a.test_id=p.test_id "
                          "WHERE a.attempt_id=%s", (attempt_id,)).fetchone()
    return {"plan": row[0] if row else None}


class PhotoItems(BaseModel):
    items: list[upload_api.PhotoItem]


@router.post("/api/exam/{attempt_id}/photo-links")
def photo_links(attempt_id: str, req: PhotoItems) -> dict:
    return upload_api.photo_links(upload_api.PhotoLinksRequest(attempt_id=attempt_id, items=req.items))


@router.get("/api/exam/{attempt_id}/photos")
def photos(attempt_id: str) -> dict:
    with db.connect() as con:
        rows = [dict(zip(["question_id", "slot", "status", "quality", "reason", "blur_score"], r)) for r in con.execute(
            "SELECT question_id, slot, status, quality, reason, blur_score FROM rough_work_ref WHERE attempt_id=%s ORDER BY question_id, slot", (attempt_id,))]
    return {"photos": rows}


def _console_url(execution_arn: str) -> str:
    region = os.getenv("AWS_REGION", "ap-south-1")
    return f"https://{region}.console.aws.amazon.com/states/home?region={region}#/v2/executions/details/{execution_arn}"


@router.post("/api/exam/{attempt_id}/analyse", dependencies=[Depends(need_code)])
def analyse(attempt_id: str, request: Request) -> dict:
    """Start the analysis: a Step Functions execution in the cloud (STATE_MACHINE_ARN set), a local thread otherwise."""
    from mindmap.ai import limits
    with db.connect() as con:
        row = con.execute("SELECT status, student_id, test_id FROM attempt WHERE attempt_id=%s", (attempt_id,)).fetchone()
        chunks = con.execute("SELECT count(*) FROM telemetry_chunk WHERE attempt_id=%s", (attempt_id,)).fetchone()[0]
    if not row:
        raise HTTPException(404, "unknown attempt")
    if row[0] == "in_progress" or not chunks:
        raise HTTPException(409, "the test is not submitted and uploaded yet")
    try:
        left = limits.consume("analysis", limits.visitor(request.client.host if request.client else None))
    except limits.LimitReached as e:
        raise HTTPException(429, str(e))
    arn = os.getenv("STATE_MACHINE_ARN")
    if not arn:
        return {"started": attempt_run.start(attempt_id), "analysis_runs_left_today": left, "engine": "local thread"}
    import json
    import time

    import boto3

    from mindmap.ai.client import provider_name
    attempt_run.init(attempt_id)
    ex = boto3.client("stepfunctions").start_execution(
        stateMachineArn=arn, name=f"{attempt_id}-{int(time.time())}",
        input=json.dumps({"tests": [row[2]], "attempt_ids": [attempt_id], "students": [row[1]], "strategy_test": attempt_run.UPCOMING,
                          "provider": "claude" if provider_name() == "claude" else "recorded"}))
    with db.connect() as con:
        con.execute("UPDATE attempt SET analysis_execution=%s WHERE attempt_id=%s", (ex["executionArn"], attempt_id))
        con.commit()
    return {"started": True, "analysis_runs_left_today": left, "engine": "step-functions", "execution": ex["executionArn"],
            "console_url": _console_url(ex["executionArn"])}


@router.get("/api/ai/status")
def ai_status() -> dict:
    from mindmap.ai import budget
    from mindmap.ai.client import provider_name
    return {"provider": provider_name(), **budget.status()}


@router.get("/api/exam/{attempt_id}/progress")
def progress(attempt_id: str) -> dict:
    out = attempt_run.progress(attempt_id)
    with db.connect() as con:
        r = con.execute("SELECT analysis_execution FROM attempt WHERE attempt_id=%s", (attempt_id,)).fetchone()
    if r and r[0] and os.getenv("STATE_MACHINE_ARN"):
        import boto3
        d = boto3.client("stepfunctions").describe_execution(executionArn=r[0])
        out["execution"] = {"status": d["status"], "console_url": _console_url(r[0])}
        out["running"] = d["status"] == "RUNNING"
        if d["status"] in ("FAILED", "TIMED_OUT", "ABORTED"):
            out["failed"] = True
    return out


@router.get("/api/attempt/{attempt_id}/card/{question_id}")
def card(attempt_id: str, question_id: str) -> dict:
    with db.connect() as con:
        r = con.execute("SELECT c.diagnosis, c.minutes_saveable, c.ai_used, c.card, q.stem, q.section, q.concept, q.answer_key "
                        "FROM question_card c JOIN attempt a USING (attempt_id) JOIN question q ON q.test_id=a.test_id AND q.question_id=c.question_id "
                        "WHERE c.attempt_id=%s AND c.question_id=%s", (attempt_id, question_id)).fetchone()
        if not r:
            raise HTTPException(404, "no such card")
        ruling = con.execute("SELECT approach_id, matches_specified, other_description, error_type, error_step, checks, confidence, model, retried_on_sonnet "
                             "FROM ai_ruling WHERE attempt_id=%s AND question_id=%s", (attempt_id, question_id)).fetchone()
        tri = con.execute("SELECT time_ratio, speed_bucket, labels FROM triage WHERE attempt_id=%s AND question_id=%s", (attempt_id, question_id)).fetchone()
        ph = con.execute("SELECT s3_key, slot, status, is_real FROM rough_work_ref WHERE attempt_id=%s AND question_id=%s ORDER BY slot", (attempt_id, question_id)).fetchall()
    from mindmap.common import s3
    from mindmap.common.settings import settings
    return {"question_id": question_id, "diagnosis": Q.DIAG_LABEL[r[0]], "minutes_saveable": r[1], "ai_used": r[2], "card": r[3],
            "stem": r[4], "section": r[5], "concept": r[6], "answer_key": r[7],
            "ruling": dict(zip(["approach_id", "matches_specified", "other_description", "error_type", "error_step", "checks", "confidence", "model", "retried"], ruling)) if ruling else None,
            "triage": dict(zip(["time_ratio", "speed_bucket", "labels"], tri)) if tri else None,
            "photos": [{"slot": p[1], "status": p[2], "real": p[3], "url": s3.presign_get(p[0], settings().s3_bucket_photos)} for p in ph if p[2] == "accepted"]}


@router.get("/api/howitworks")
def how() -> dict:
    return Q.how_page()
