"""M12: the UI is read-only and renders the numbers the pipeline produced."""
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from mindmap.api.app import app  # noqa: E402


EXAM_POSTS = {"/api/exam/start", "/v1/upload-link"}     # the exam app's only write endpoints


@pytest.fixture(scope="module")
def client():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    if not c.execute("SELECT 1 FROM strategy_plan LIMIT 1").fetchone():
        pytest.skip("run the pipeline first (make demo)")
    c.close()
    return TestClient(app)


def test_every_route_is_get_only():
    for r in app.routes:
        methods = getattr(r, "methods", None)
        if methods and r.path not in EXAM_POSTS:
            assert methods <= {"GET", "HEAD"}, (r.path, methods)


def test_writes_are_refused(client):
    for path in ("/attempt/att_8812", "/system", "/api/system"):
        for verb in ("post", "put", "delete", "patch"):
            assert getattr(client, verb)(path).status_code == 405


def test_feedback_page_shows_the_q14_story(client):
    html = client.get("/attempt/att_8812").text
    assert "Q14: substitution instead of king" in html or "substitution instead of king&#39;s property" in html
    assert "8.5 min" in html and "Maths" in html and "verified" in html


def test_profile_page_shows_fixed_size_and_actions(client):
    html = client.get("/student/s_1042/profile").text
    assert html.count("44 rows") == 4 and "recurring" in html and "<svg" in html
    kabir = client.get("/student/s_3110/profile").text
    assert "resolved" in kabir


def test_strategy_page_shows_prompt_and_token_count(client):
    html = client.get("/student/s_1042/strategy/GT4").text
    assert "tokens of 1500" in html and "CANDIDATES:" in html and "Section order" in html


def test_system_page_and_chart(client):
    html = client.get("/system").text
    assert "Token ledger" in html and "Cost per test" in html and "cache" in html.lower()
    chart = client.get("/chart.png")
    assert chart.status_code in (200, 404)
    j = client.get("/api/system").json()
    assert j["model_calls"] > 0 and j["cache_hits"] >= 0


def test_unknown_ids_are_404(client):
    for p in ("/attempt/nope", "/student/x/profile", "/student/s_1042/strategy/GT9", "/api/attempt/nope"):
        assert client.get(p).status_code == 404
