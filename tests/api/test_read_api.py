"""M6: the read API (shared by the local app and the Lambda app)."""
import pytest
from fastapi.testclient import TestClient

from mindmap.api import lambda_app, read


def test_every_read_route_is_get_only_and_present_in_both_apps():
    paths = {"/api/attempt/{attempt_id}", "/api/profile/{student_id}", "/api/strategy/{student_id}/{test_id}", "/api/system", "/chart.png"}
    assert {r.path for r in read.router.routes} == paths and all(r.methods == {"GET"} for r in read.router.routes)
    assert paths <= set(lambda_app.app.openapi()["paths"])
    from mindmap.api.app import app
    assert paths <= set(app.openapi()["paths"]) | {"/chart.png"}


@pytest.fixture
def client():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except (psycopg.OperationalError, RuntimeError):
        pytest.skip("local Postgres not running")
    if not c.execute("SELECT 1 FROM strategy_plan WHERE student_id='s_1042'").fetchone():
        pytest.skip("run the pipeline first")
    c.close()
    return TestClient(lambda_app.app)


def test_lambda_app_serves_the_report_data(client):
    a = client.get("/api/attempt/att_8812").json()
    assert a["totals"]["saveable_min"] == 13.7 and a["time_sinks"][0]["q"] in ("Q14", "Q13", "Q15") and "over_time" in a
    assert any(s["saveable"] == 8.5 and "substitution instead of king" in s["line"] for s in a["time_sinks"])
    p = client.get("/api/profile/s_1042").json()
    assert p["sizes"][0]["rows"] == 44 and any(r["last"] == "recurring" for r in p["traits"])
    st = client.get("/api/strategy/s_1042/GT4").json()
    assert st["prompt_tokens"] <= 1500 and len(st["candidates"]) == 3 and st["section_cards"]
    assert client.get("/api/system").json()["model_calls"] > 0
    for bad in ("/api/attempt/nope", "/api/profile/nope", "/api/strategy/s_1042/GT9"):
        assert client.get(bad).status_code == 404


def test_no_secret_or_connection_string_in_any_response(client):
    import json
    blob = " ".join(json.dumps(client.get(u).json()) for u in ("/api/attempt/att_8812", "/api/profile/s_1042", "/api/strategy/s_1042/GT4", "/api/system", "/api/howitworks"))
    for needle in ("postgresql://", "sk-ant-", "DATABASE_URL", "neon.tech"):
        assert needle not in blob
