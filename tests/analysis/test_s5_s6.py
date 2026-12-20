"""M7 guards: approach medians, card diagnosis, guardrails, minutes_saveable (pure + DB)."""
import pytest

from mindmap.analysis.s5_approach import medians
from mindmap.analysis.s6_cards import decide, trust

Q = {"question_id": "Q14", "section": "Maths", "concept": "definite_integrals"}
LABELS = {"Q14_A1": "king's property", "Q14_A2": "substitution", "Q14_A3": "by parts"}
TIMING = {"Q14_A1": 176, "Q14_A2": 355, "Q14_A3": 372}


def ruling(**k):
    r = {"approach_id": "Q14_A2", "error_type": "none", "error_step": None, "confidence": 0.93,
         "checks": {"steps_shown": True, "diagram_used": False}}
    r.update(k)
    return r


def card(fact_kw=None, tri_kw=None, rul="default", med=298, timing=TIMING):
    fact = {"time_sec": 686, "status": "correct", "change_direction": "none", **(fact_kw or {})}
    tri = {"time_ratio": 2.3, "speed_bucket": "slow", "labels": ["slow_correct"], **(tri_kw or {})}
    return decide(Q, fact, tri, med, ruling() if rul == "default" else rul, timing, LABELS, "Q14_A1")


# ---- S5 -----------------------------------------------------------------------------------------
def test_medians_need_ten_correct_solvers_and_use_lower_median():
    rows = [("Q1", "Q1_A1", t) for t in (10, 20, 30, 40, 50, 60, 70, 80, 90, 100)]        # n=10 -> kept
    rows += [("Q1", "Q1_A2", t) for t in range(9)]                                      # n=9 -> dropped
    rows += [("Q2", "Q2_A1", t) for t in (1, 2, 3, 4)] * 3                              # n=12
    out = medians(rows, 10)
    assert ("Q1", "Q1_A1", 10, 50) in out                                               # lower of 50/60
    assert all(a != "Q1_A2" for _, a, _, _ in out) and ("Q2", "Q2_A1", 12, 2) in out


# ---- S6: the headline example -------------------------------------------------------------------
def test_q14_substitution_vs_kings_property_8_5_minutes():
    c = card()
    assert c["diagnosis"] == "inefficient_method" and c["minutes_saveable"] == 8.5 and c["ai_used"]
    assert c["card"]["line"] == "Q14: substitution instead of king's property, 8.5 min saveable"


def test_using_the_specified_approach_slowly_is_a_time_sink_not_a_method_problem():
    c = card(rul=ruling(approach_id="Q14_A1"))
    assert c["diagnosis"] == "time_sink" and c["minutes_saveable"] == round((686 - 298) / 60, 1)


def test_method_not_slower_on_average_is_not_inefficient():
    c = card(timing={"Q14_A1": 176, "Q14_A2": 170})
    assert c["diagnosis"] == "time_sink"


def test_small_saving_is_not_flagged():
    c = card(fact_kw={"time_sec": 200}, tri_kw={"labels": [], "time_ratio": 0.7, "speed_bucket": "normal"})
    assert c["diagnosis"] == "ok" and c["minutes_saveable"] == 0


# ---- S6: guardrails -----------------------------------------------------------------------------
def test_low_confidence_ruling_is_ignored():
    c = card(rul=ruling(confidence=0.69))
    assert not c["ai_used"] and c["card"]["ignored_ai"] == "low_confidence" and c["approach_id"] is None
    assert c["diagnosis"] == "time_sink"                                                # facts only


def test_ruling_that_contradicts_the_facts_is_ignored():
    ok, why = trust(ruling(error_type="concept"), {"status": "correct", "change_direction": "none"})
    assert not ok and why.startswith("contradicts_facts")
    ok, why = trust(ruling(error_type="none"), {"status": "wrong", "change_direction": "none"})
    assert not ok and why.startswith("contradicts_facts")
    ok, _ = trust(ruling(error_type="none"), {"status": "wrong", "change_direction": "right_to_wrong"})
    assert ok                                                                            # work right, answer changed


@pytest.mark.parametrize("et", ["off_topic", "unreadable"])
def test_unusable_photos_are_ignored(et):
    assert not trust(ruling(error_type=et, confidence=0.95), {"status": "wrong", "change_direction": "none"})[0]


def test_diagnoses_for_wrong_answers():
    wrong = {"status": "wrong", "time_sec": 90}
    t = {"time_ratio": 1.0, "speed_bucket": "normal", "labels": ["wrong"]}
    assert card(wrong, t, ruling(error_type="sign_error", error_step=2))["card"]["line"] == \
        "Q14: sign error at step 2 (definite integrals)"
    assert card(wrong, t, ruling(error_type="concept"))["diagnosis"] == "concept_error"
    assert card(wrong, t, None)["diagnosis"] == "unclassified_wrong"                    # no photo / no ruling
    fast = {**t, "speed_bucket": "fast"}
    assert card(wrong, fast, None)["diagnosis"] == "careless_guess"
    r2w = card({**wrong, "change_direction": "right_to_wrong"}, t, ruling(error_type="none"))
    assert r2w["diagnosis"] == "changed_right_to_wrong" and r2w["ai_used"]


def test_long_skip_is_a_time_sink():
    c = card({"status": "skipped", "time_sec": 521}, {"time_ratio": 3.1, "speed_bucket": "slow", "labels": ["long_skip"]},
             None, med=170)
    assert c["diagnosis"] == "time_sink" and c["minutes_saveable"] == round((521 - 170) / 60, 1)


# ---- DB: the real pipeline output ---------------------------------------------------------------
@pytest.fixture
def con():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    if not c.execute("SELECT 1 FROM question_card LIMIT 1").fetchone():
        pytest.skip("run `make analyze` first")
    yield c
    c.close()


def test_att_8812_q14_card_in_the_database(con):
    d, sv, used, line = con.execute("SELECT diagnosis, minutes_saveable, ai_used, card->>'line' FROM question_card "
                                    "WHERE attempt_id='att_8812' AND question_id='Q14'").fetchone()
    assert (d, sv, used) == ("inefficient_method", 8.5, True)
    assert line == "Q14: substitution instead of king's property, 8.5 min saveable"


def test_ignored_rulings_are_exactly_the_two_guardrail_cases(con):
    got = {(a, q): why.split(":")[0] for a, q, why in con.execute(
        "SELECT attempt_id, question_id, card->>'ignored_ai' FROM question_card WHERE card->>'ignored_ai' IS NOT NULL")}
    assert got == {("att_8912", "Q20"): "low_confidence", ("att_8813", "Q18"): "contradicts_facts"}


def test_minutes_saveable_is_never_negative_and_ok_cards_save_nothing(con):
    assert con.execute("SELECT count(*) FROM question_card WHERE minutes_saveable < 0 OR "
                       "(diagnosis='ok' AND minutes_saveable <> 0)").fetchone()[0] == 0
