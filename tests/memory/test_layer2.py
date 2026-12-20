"""M8 guards: summary rules, insight prompt budget (guard b), code verification, zero-new-calls."""
import re

import pytest

from mindmap.ai import tokens
from mindmap.ai.schemas import ACTION_IDS, Insight
from mindmap.common.settings import rules
from mindmap.memory import layer2_insight as L
from mindmap.memory.layer2_summary import compute

BUDGET = 1500


def mk(n=10, section="Maths"):
    qs = [{"question_id": f"Q{i}", "section": section, "concept": f"concept_{i}", "marks_correct": 4, "marks_wrong": -1}
          for i in range(1, n + 1)]
    facts = {q["question_id"]: {"time_sec": 60, "status": "correct", "visit_order": i, "change_direction": "none"}
             for i, q in enumerate(qs, 1)}
    cards = {q["question_id"]: {"diagnosis": "ok", "minutes_saveable": 0.0,
                                "card": {"line": f"{q['question_id']}: fine", "ratio": 1.0, "ai": None}} for q in qs}
    cstat = {q["question_id"]: {"median_s": 60, "pct_correct": 50.0} for q in qs}
    return qs, facts, cards, cstat


# ---- summary rules -------------------------------------------------------------------------------
def test_time_sink_rules_and_store_minimum():
    qs, facts, cards, cstat = mk(10)
    for f in facts.values():
        f["time_sec"] = 62                         # tiny excess everywhere so there is something to pad with
    facts["Q1"]["time_sec"] = 60 + 181            # excess 3.02 min -> qualifies (abs rule)
    facts["Q2"]["time_sec"] = 60 * 2 + 90         # 2.5x median, excess 1.5 min -> qualifies (ratio rule)
    facts["Q3"]["time_sec"] = 60 + 170            # excess 2.8 min, 3.8x median? no: 230/60 = 3.8x and excess 170s >= 90 -> qualifies
    facts["Q4"]["time_sec"] = 75                  # excess 15s, not a sink
    s = compute({"duration_min": 60}, qs, facts, cards, cstat)
    got = {x["q"]: x["qualifies"] for x in s["time_sinks"]}
    assert got["Q1"] and got["Q2"] and got["Q3"]
    assert len(s["time_sinks"]) >= rules()["time_sinks"]["store_min"]       # padded to 5 with the next largest
    assert [x["excess_s"] for x in s["time_sinks"]] == sorted((x["excess_s"] for x in s["time_sinks"]), reverse=True)


def test_ratio_rule_needs_enough_absolute_excess():
    qs, facts, cards, cstat = mk(6)
    facts["Q1"]["time_sec"] = 60 * 2 + 20         # 2.3x median but excess only 80s < 90s -> not a sink
    s = compute({"duration_min": 60}, qs, facts, cards, cstat)
    assert not next(x for x in s["time_sinks"] if x["q"] == "Q1")["qualifies"]


def test_marks_sections_and_late_behaviour():
    qs, facts, cards, cstat = mk(10)
    facts["Q10"]["status"] = "wrong"
    cards["Q10"] = {"diagnosis": "careless_guess", "minutes_saveable": 0.0, "card": {"line": "Q10: x", "ratio": 0.3, "ai": None}}
    s = compute({"duration_min": 10}, qs, facts, cards, cstat)             # 10 min test: last 10 min = everything
    assert s["totals"]["marks"] == 9 * 4 - 1 and s["totals"]["wrong"] == 1
    assert s["sections"]["Maths"]["attempted"] == 10 and s["behaviour"]["n_fast_wrong"] == 1
    assert s["behaviour"]["late"]["n"] == 10 and s["behaviour"]["first_section"] == "Maths"


# ---- prompt: budget + no dumping (guard a, b) ----------------------------------------------------
def worst_case_summary():
    sinks = [{"q": f"Q{i}", "section": "Maths", "concept": "integration_by_parts_and_substitution", "time_s": 900 + i,
              "median_s": 120, "excess_s": 780 + i, "diagnosis": "inefficient_method", "cost_min": 13.0, "qualifies": True,
              "status": "correct", "line": f"Q{i}: substitution instead of king's property, 13.0 min saveable"}
             for i in range(1, 16)]                                     # more than send_max
    wrong = [{"q": f"Q{i}", "concept": "organic_named_reactions", "section": "Chemistry", "diagnosis": "sign_error",
              "time_min": 9.9, "line": f"Q{i}: sign error at step 3 (organic named reactions)"} for i in range(20, 32)]
    sec = {n: {"questions": 10, "attempted": 10, "correct": 5, "wrong": 5, "marks": 15, "accuracy_pct": 50,
               "time_min": 33.3, "typical_min": 20.0, "over_min": 13.3, "class_acc_pct": 51}
           for n in ("Physics", "Chemistry", "Maths")}
    beh = {"first_section": "Maths", "nav_sections": [], "n_over_5min": 9, "n_fast_wrong": 9, "n_right_to_wrong": 7,
           "late": {"n": 12, "avg_s": 24, "acc_pct": 25, "early_avg_s": 171, "early_acc_pct": 61},
           "unused_min": 3.9, "time_used_min": 56.1}
    totals = {"questions": 30, "attempted": 30, "correct": 14, "wrong": 16, "skipped": 0, "marks": 40, "max_marks": 120,
              "duration_min": 60, "accuracy_pct": 47, "saveable_min": 13.7}
    return {"totals": totals, "sections": sec, "time_sinks": sinks, "wrong_items": wrong, "behaviour": beh,
            "concepts": {}, "diagnoses": {}}


def test_insight_prompt_stays_under_budget_even_in_the_worst_case():
    prev = "Maths ran 19.4 min over the typical pace and Q14's method cost 8.5 min across the whole paper today."
    system, user, refs = L.build_prompt({"test_id": "GT10", "kind": "mock"}, worst_case_summary(), prev)
    total = tokens.count_text(system) + tokens.count_text(user)
    assert total <= BUDGET, total
    n_sinks = len([r for r in refs.values() if r["kind"] == "S"])
    assert 3 <= n_sinks <= rules()["time_sinks"]["send_max"]            # never more than 10 sent


def test_insight_prompt_has_no_events_ids_or_base64():
    system, user, _ = L.build_prompt({"test_id": "GT1", "kind": "mock"}, worst_case_summary(), None)
    for bad in ("ev_att_", "event_id", "seq_no", "mono_ms", "client_ts", "question_entered", "base64", "/9j/", "att_8"):
        assert bad not in system + user


# ---- verification: every kind of lie is caught ---------------------------------------------------
@pytest.fixture
def ctx():
    summ = worst_case_summary()
    system, user, refs = L.build_prompt({"test_id": "GT1", "kind": "mock"}, summ, "Old headline")
    return summ, user, refs


def good_insight(ctx):
    summ, user, refs = ctx
    return Insight.model_validate(L.draft_insight("GT1", summ, refs))


def failed(ctx, ins, prev="Old headline"):
    return {c["check"] for c in L.verify(ins, ctx[2], ctx[1], "GT1", prev) if not c["ok"]}


def test_template_insight_verifies_by_construction(ctx):
    assert failed(ctx, good_insight(ctx)) == set()


def test_unknown_ref_is_caught(ctx):
    ins = good_insight(ctx)
    ins.findings[0].evidence = ["S99"]
    assert "every evidence ref exists in the prompt" in failed(ctx, ins)


def test_wrong_impact_is_caught(ctx):
    ins = good_insight(ctx)
    ins.findings[0].impact_min += 5
    assert "impact_min equals the sum of cited [cost] values" in failed(ctx, ins)


def test_invented_number_is_caught(ctx):
    ins = good_insight(ctx)
    ins.headline = "You lost 77.7 minutes."
    assert "every number in the text appears in the prompt" in failed(ctx, ins)


def test_unlisted_question_is_caught(ctx):
    ins = good_insight(ctx)
    ins.findings[0].text = "Q99 was slow."
    assert "no question mentioned that is not listed" in failed(ctx, ins)


def test_long_headline_and_repeated_headline_are_caught(ctx):
    ins = good_insight(ctx)
    ins.headline = " ".join(["word"] * 21)
    assert "headline <= 20 words" in failed(ctx, ins)
    ins.headline = "Old headline"
    assert "headline is new" in failed(ctx, ins)


def test_target_not_in_evidence_is_caught(ctx):
    ins = good_insight(ctx)
    ins.findings[0].target = "thermodynamics"
    assert "finding targets come from their evidence lines" in failed(ctx, ins)


def test_action_outside_allowed_list_is_rejected():
    base = {"headline": "h", "findings": [{"type": "habit", "target": "GT1", "evidence": ["B1"], "impact_min": 0,
                                           "confidence": 0.8, "text": "t"}]}
    with pytest.raises(ValueError):
        Insight.model_validate({**base, "actions": [{"action_id": "buy_a_tutor", "target": "GT1"}]})
    with pytest.raises(ValueError):                                   # more than 3 actions
        Insight.model_validate({**base, "actions": [{"action_id": a, "target": "GT1"} for a in ACTION_IDS[:4]]})


# ---- DB: the real pipeline -----------------------------------------------------------------------
@pytest.fixture
def con():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    if not c.execute("SELECT 1 FROM test_insight LIMIT 1").fetchone():
        pytest.skip("run `make analyze` first")
    yield c
    c.close()


def test_all_stored_insights_are_verified_and_under_budget(con):
    rows = con.execute("SELECT attempt_id, verified, prompt_tokens, source, checks FROM test_insight WHERE attempt_id NOT LIKE 'att_new_%%'").fetchall()
    assert len(rows) == 12
    for a, ver, ptok, src, checks in rows:
        assert ver and all(c["ok"] for c in checks), a
        assert ptok <= BUDGET, (a, ptok)
        assert src in ("haiku", "sonnet", "template")


def test_failed_verification_goes_to_sonnet(con):
    assert con.execute("SELECT source FROM test_insight WHERE attempt_id='att_8813'").fetchone()[0] == "sonnet"


def test_insight_rerun_makes_zero_new_calls(con):
    def calls():
        return con.execute("SELECT count(*) FROM token_ledger WHERE NOT cache_hit").fetchone()[0]
    before = calls()
    con.commit()
    L.run_bundle("GT1", ["att_8812", "att_8912", "att_9012"])
    L.run_bundle("GT2", ["att_8813"])
    assert calls() == before
