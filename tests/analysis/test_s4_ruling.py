"""M6 guards on the real pipeline output (needs `make analyze`). Guard (d): re-running makes no AI calls."""
import pytest

from mindmap.analysis import s4_ruling


@pytest.fixture
def con():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    if not c.execute("SELECT 1 FROM ai_ruling LIMIT 1").fetchone():
        pytest.skip("run `make analyze` first")
    yield c
    c.close()


def test_every_stored_approach_id_is_in_the_question_list(con):
    bad = con.execute("""SELECT r.attempt_id, r.question_id, r.approach_id FROM ai_ruling r
                         JOIN attempt a USING (attempt_id)
                         LEFT JOIN approach ap ON ap.test_id=a.test_id AND ap.approach_id=r.approach_id
                         WHERE ap.approach_id IS NULL""").fetchall()
    assert bad == []


def test_retry_paths(con):
    q15 = con.execute("SELECT approach_id, model, retried_on_sonnet FROM ai_ruling WHERE attempt_id='att_8812' "
                      "AND question_id='Q15'").fetchone()
    assert q15 == ("Q15_A2", "claude-sonnet-5-5", True)             # invalid id -> Sonnet fixed it
    q17 = con.execute("SELECT error_type, confidence, retried_on_sonnet FROM ai_ruling WHERE attempt_id='att_8813' "
                      "AND question_id='Q17'").fetchone()
    assert q17 == ("sign_error", 0.91, True)                        # low confidence -> Sonnet
    off = con.execute("SELECT confidence FROM ai_ruling WHERE attempt_id='att_8912' AND question_id='Q20'").fetchone()
    assert off[0] < 0.7                                             # stays low: S6 must ignore it


def test_rerun_makes_zero_new_ai_calls(con):
    def calls():
        return con.execute("SELECT count(*) FROM token_ledger WHERE NOT cache_hit").fetchone()[0]
    before = calls()
    con.commit()
    s4_ruling.run_bundle("GT1", ["att_8812", "att_8912"])
    s4_ruling.run_bundle("GT2", ["att_8813"])
    assert calls() == before
    assert con.execute("SELECT count(*) FROM token_ledger WHERE cache_hit").fetchone()[0] > 0


def test_off_topic_photo_is_not_retried_on_sonnet(con):
    """Claude called the Q14 photo off_topic at 0.1 confidence; retrying on a model 19x dearer cannot change that."""
    import inspect
    src = inspect.getsource(s4_ruling.run_bundle)
    assert 'ruling.error_type != "off_topic"' in src
