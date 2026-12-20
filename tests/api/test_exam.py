"""Exam-app API and the events list in demo.md."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mindmap.api.app import app
from mindmap.ingestion.models import EventType
from typing import get_args

ROOT = Path(__file__).resolve().parents[2]


def test_demo_md_lists_every_event_type_the_server_accepts():
    doc = (ROOT / "demo.md").read_text()
    for t in get_args(EventType):
        assert f"`{t}`" in doc, t
    assert len(get_args(EventType)) == 14


def test_event_types_match_the_database_constraint():
    sql = (ROOT / "db" / "migrations" / "011_exam_events.sql").read_text()
    assert set(re.findall(r"'([a-z_]+)'", sql)) == set(get_args(EventType))


def test_exam_config_hides_answer_keys():
    c = TestClient(app).get("/api/exam/config").json()
    assert len(c["questions"]) == 6 and c["duration_min"] == 5
    assert all("answer" not in q for q in c["questions"])


@pytest.fixture
def client():
    import psycopg
    from mindmap.common import db
    try:
        db.connect().close()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    return TestClient(app)


def test_start_creates_attempt_and_server_view_is_empty(client):
    s = client.post("/api/exam/start", json={"name": "T"}).json()
    assert s["attempt_id"].startswith("att_new_") and s["test_id"] == "DM1"
    v = client.get(f"/api/exam/{s['attempt_id']}/server").json()
    assert v["total_events"] == 0 and v["status"] == "in_progress"
    link = client.post("/v1/upload-link", json={"attempt_id": s["attempt_id"], "seq_from": 1, "seq_to": 3}).json()
    assert link["key"].endswith("/DM1/%s/1-3.json.gz" % s["attempt_id"]) and link["url"].startswith("http")
    assert client.get("/api/exam/nope/server").status_code == 404


def test_access_code_gates_analysis_and_auth(client, monkeypatch):
    monkeypatch.setenv("DEMO_CODE", "sesame")
    assert client.post("/api/auth", json={"code": "no"}).status_code == 401
    assert client.post("/api/auth", json={"code": "sesame"}).json()["ok"]
    s = client.post("/api/exam/start", json={"name": "T"}).json()
    assert client.post(f"/api/exam/{s['attempt_id']}/analyse").status_code == 401           # no code
    r = client.post(f"/api/exam/{s['attempt_id']}/analyse", headers={"x-demo-code": "sesame"})
    assert r.status_code == 409                                                              # code ok, but not submitted yet


def test_coach_plan_is_scaled_to_the_test_length(client):
    s = client.post("/api/exam/start", json={"name": "T", "coach": True}).json()
    p = s["plan"]
    assert p and sum(p["boxes_min"].values()) + p["review_min"] <= 5.01 and p["per_question_cap_min"] < 1
    assert client.get(f"/api/exam/{s['attempt_id']}/plan").json()["plan"]["section_order"] == p["section_order"]
    assert client.post("/api/exam/start", json={"name": "T"}).json()["plan"] is None


def test_explore_list_excludes_reviewer_students(client):
    ids = [x["student_id"] for x in client.get("/api/students").json()["students"]]
    assert ids == ["s_1042", "s_2077", "s_3110"]
