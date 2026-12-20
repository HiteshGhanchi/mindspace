"""Exam-app API: start an attempt, hand out pre-signed upload links, show what the server stored.

Thin layer over mindmap/ingestion and Postgres. The browser never holds S3 credentials.
"""
from __future__ import annotations

import secrets

import yaml
from fastapi import APIRouter, HTTPException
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


@router.get("/api/exam/config")
def exam_config() -> dict:
    return public_config(demo_config())


class StartReq(BaseModel):
    name: str = "Reviewer"


@router.post("/api/exam/start")
def start(req: StartReq) -> dict:
    cfg = demo_config()
    sid, aid = f"s_new_{secrets.token_hex(3)}", f"att_new_{secrets.token_hex(4)}"
    with db.connect() as con:
        ensure_demo_test(con)
        con.execute("INSERT INTO student (student_id, tenant_id, name, persona, is_background) VALUES (%s,'001',%s,'new student',false)",
                    (sid, req.name[:40] or "Reviewer"))
        con.execute("INSERT INTO attempt (attempt_id, tenant_id, student_id, test_id) VALUES (%s,'001',%s,%s)", (aid, sid, cfg["test_id"]))
        con.commit()
    return {"attempt_id": aid, "student_id": sid, "tenant_id": "001", "test_id": cfg["test_id"], "config": public_config(cfg)}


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
