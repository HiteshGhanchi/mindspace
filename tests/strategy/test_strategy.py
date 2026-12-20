"""M10 guards: planner/scorer, validator, template fallback, plan-vs-actual, prompt budget after 10 tests (guard b)."""
import pytest

from mindmap.ai import tokens
from mindmap.ai.prompts import strategy as P
from mindmap.ai.schemas import RULE_IDS, StrategyChoice
from mindmap.common.settings import rules
from mindmap.strategy import follow, planner, scorer, validator

SECS = ["Physics", "Maths", "Chemistry"]


def model(**tr):
    s = {n: {"acc": a, "speed": sp, "typical_min": 15.0, "class_acc": 0.5, "conf": 3.0}
         for n, a, sp in (("Physics", 0.5, 1.0), ("Maths", 0.7, 1.0), ("Chemistry", 0.4, 1.0))}
    return {"duration": 60, "n_per_section": 10, "marks_correct": 4, "marks_wrong": -1, "sections": s,
            "traits": {"overruns_hard_questions": 0.0, "late_rush": 0.0, "second_guessing": 0.0, **tr},
            "weak_concepts": ["vectors"]}


# ---- planner / scorer ----------------------------------------------------------------------------
def test_planner_enumerates_72_and_keeps_3_distinct_sorted_plans():
    c = rules()["strategy"]
    assert 6 * len(c["timebox_options"]) * len(c["cap_options_min"]) * 2 == 72
    top = planner.candidates(model())
    assert [p["id"] for p in top] == ["P1", "P2", "P3"]
    assert [p["score"] for p in top] == sorted((p["score"] for p in top), reverse=True)
    assert len({(tuple(p["order"]), tuple(p["box"].values()), p["endgame"]) for p in top}) == 3
    for p in top:
        assert sorted(p["order"]) == sorted(SECS)
        review = rules()["strategy"]["review_min"] if p["endgame"] == "review5" else 0
        assert sum(p["box"].values()) + review <= 60 + 1e-6
        assert set(p["rules"]) <= set(RULE_IDS) and len(p["rules"]) <= rules()["strategy"]["max_rules"]


def test_strongest_section_first_wins_when_everything_else_is_equal():
    assert planner.candidates(model())[0]["order"][0] == "Maths"


def test_late_rush_penalises_the_last_slot_and_review_softens_it():
    plan = {"order": SECS, "cap_min": 5, "endgame": "none", "box": {s: 20 for s in SECS}}
    base = scorer.score_plan(model(), plan)[0]
    rush = scorer.score_plan(model(late_rush=1.0), plan)[0]
    reviewed = scorer.score_plan(model(late_rush=1.0), {**plan, "endgame": "review5"})[0]
    assert rush < base and reviewed > rush


def test_too_little_time_loses_marks():
    m = model()
    full = scorer.score_plan(m, {"order": SECS, "cap_min": 5, "endgame": "none", "box": {s: 20 for s in SECS}})[0]
    squeezed = scorer.score_plan(m, {"order": SECS, "cap_min": 5, "endgame": "none", "box": {"Physics": 5, "Maths": 5, "Chemistry": 5}})[0]
    assert squeezed < full


# ---- validator -----------------------------------------------------------------------------------
@pytest.fixture
def cands():
    return planner.candidates(model())


def choice(c, **kw):
    p = c[0]
    d = {"chosen": "P1", "section_order": p["order"], "time_box_min": dict(p["box"]), "per_question_cap_min": p["cap_min"],
         "endgame": p["endgame"], "rules": ["cap_per_question"], "why": ["Maths first: 70% accuracy."]}
    d.update(kw)
    return StrategyChoice.model_validate(d)


def failed(c, ch, prompt="Maths first 70% accuracy"):
    return {x["check"] for x in validator.validate(ch, c, 60, SECS, prompt) if not x["ok"]}


def test_unchanged_plan_passes(cands):
    assert failed(cands, choice(cands)) == set()


def test_box_within_ten_percent_ok_eleven_fails(cands):
    p = cands[0]
    s = p["order"][0]
    ok = dict(p["box"]); ok[s] = p["box"][s] * 1.09
    assert "each box within 10% of the plan" not in failed(cands, choice(cands, time_box_min=ok))
    bad = dict(p["box"]); bad[s] = p["box"][s] * 1.12
    assert "each box within 10% of the plan" in failed(cands, choice(cands, time_box_min=bad))


def test_sum_over_duration_is_caught(cands):
    p = cands[0]
    big = {s: v * 1.09 for s, v in p["box"].items()}
    assert "boxes + review <= test duration" in failed(cands, choice(cands, time_box_min=big))


def test_order_must_be_the_plans_permutation(cands):
    assert "section_order is the chosen plan's order" in failed(cands, choice(cands, section_order=list(reversed(cands[0]["order"]))))
    assert "section_order is a permutation of the sections" in failed(cands, choice(cands, section_order=["Physics", "Maths", "Maths"]))


def test_unknown_plan_cap_and_rules(cands):
    assert "chosen plan is one of the candidates" in failed(cands, choice(cands, chosen="P9"))
    assert "cap within 10% of the plan" in failed(cands, choice(cands, per_question_cap_min=cands[0]["cap_min"] * 1.5))
    assert "rules come from the allowed list" in failed(cands, choice(cands, rules=["buy_a_tutor"]))
    assert "endgame matches the chosen plan" in failed(cands, choice(cands, endgame="none" if cands[0]["endgame"] != "none" else "review5"))


def test_invented_number_in_why_is_caught_but_plan_numbers_are_allowed(cands):
    assert "numbers in why appear in the prompt or the plan" in failed(cands, choice(cands, why=["You will gain 99 marks."]))
    cap = cands[0]["cap_min"]
    assert "numbers in why appear in the prompt or the plan" not in failed(cands, choice(cands, why=[f"Cap at {cap} min."]))


def test_template_fallback_is_valid_by_construction(cands):
    ch = validator.template_choice(cands, ["Maths first: 70% accuracy."])
    assert failed(cands, ch) == set() and ch.chosen == "P1"


# ---- plan vs actual ------------------------------------------------------------------------------
CH = {"section_order": ["Maths", "Physics", "Chemistry"], "time_box_min": {"Maths": 30, "Physics": 13, "Chemistry": 12},
      "per_question_cap_min": 5, "endgame": "review5"}


def actual(**kw):
    s = {"totals": {}, "sections": {"Maths": {"time_min": 31.0}, "Physics": {"time_min": 13.0}, "Chemistry": {"time_min": 11.0}},
         "behaviour": {"nav_sections": ["Maths", "Physics", "Chemistry"], "n_over_5min": 0, "unused_min": 5.5}}
    for k, v in kw.items():
        s["behaviour"][k] = v
    return s


def test_plan_followed_when_everything_matches():
    v = follow.check_plan(CH, actual())
    assert v["followed"] and all(v["parts"].values())


@pytest.mark.parametrize("kw,part", [({"nav_sections": ["Physics", "Maths", "Chemistry"]}, "order"),
                                     ({"n_over_5min": 2}, "cap"), ({"unused_min": 1.0}, "review")])
def test_plan_not_followed_when_a_part_breaks(kw, part):
    v = follow.check_plan(CH, actual(**kw))
    assert not v["followed"] and not v["parts"][part]


def test_overrunning_a_box_breaks_the_plan():
    a = actual(); a["sections"]["Maths"]["time_min"] = 39.0
    assert not follow.check_plan(CH, a)["parts"]["boxes"]


# ---- guard (b): strategy prompt <= 1,500 tokens after 10 tests ------------------------------------
def test_strategy_prompt_stays_under_budget_after_10_tests_worst_case():
    m = model(overruns_hard_questions=0.9, late_rush=0.9, second_guessing=0.9)
    cands = planner.candidates(m)
    long_name = "organic_named_reactions_and_coordination_compounds"
    ctx = {"layout": [("Physics", "Q1", "Q10"), ("Maths", "Q11", "Q20"), ("Chemistry", "Q21", "Q30")], "n_tests": 5,
           "trends": [f"GT{i} mock: 100/120 marks, Maths 99% 40.1m Phys 99% 11.8m Chem 99% 5.5m" for i in range(1, 11)],
           "sections_lines": [f"{s}: acc 99% (class 51%), pace 2.0x class" for s in SECS],
           "habits": [f"habit {t} recurring 5/5" for t in ("overruns_hard_questions", "late_rush", "fast_guessing", "second_guessing")],
           "strengths": ["strengths: Maths ahead of class, Physics ahead of class, answer_review"],
           "style": ["work style: draws a diagram in 16% of ruled questions, shows steps in 95%"],
           "problems": [f"- {long_name}_{i} (5/5, fix not tried)" for i in range(30)],
           "weak": [f"- {long_name.replace('_', ' ')} Q{i}(d5): mastery 0.00, recurring" for i in range(30)],
           "headlines": [f"GT{i}: Maths ran 19.4 min over the typical pace and Q14's method cost 8.5 min across it." for i in range(10)]}
    system, user = P.build(m, {"test_id": "GT11", "kind": "mock"}, ctx, cands)
    assert tokens.count_text(system) + tokens.count_text(user) <= rules()["tokens"]["prompt_budget"]


def test_strategy_prompt_has_no_events_ids_or_base64():
    m = model()
    cands = planner.candidates(m)
    ctx = {"layout": [], "n_tests": 4, "trends": ["GT1 mock: 40/120 marks"], "sections_lines": [], "habits": [], "strengths": [],
           "style": [], "problems": [], "weak": [], "headlines": []}
    system, user = P.build(m, {"test_id": "GT4", "kind": "mock"}, ctx, cands)
    for bad in ("ev_att_", "event_id", "seq_no", "mono_ms", "client_ts", "question_entered", "base64", "/9j/", "att_8"):
        assert bad not in system + user


# ---- DB: the real plans --------------------------------------------------------------------------
@pytest.fixture
def con():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    if not c.execute("SELECT 1 FROM strategy_plan LIMIT 1").fetchone():
        pytest.skip("run `make strategy` first")
    yield c
    c.close()


def test_stored_plans_are_valid_and_under_budget(con):
    rows = con.execute("SELECT student_id, prompt_tokens, validation, source, used_fallback FROM strategy_plan WHERE student_id NOT LIKE 's_new_%%' AND source<>'sample'").fetchall()
    assert len(rows) == 3
    for sid, ptok, val, src, fb in rows:
        assert ptok <= rules()["tokens"]["prompt_budget"], (sid, ptok)
        assert all(c["ok"] for c in val), sid
        assert fb == (src == "template")
    assert dict((r[0], r[3]) for r in rows)["s_2077"] == "sonnet"


def test_strategy_rerun_makes_zero_new_calls(con):
    from mindmap.strategy import run as R
    before = con.execute("SELECT count(*) FROM token_ledger WHERE NOT cache_hit").fetchone()[0]
    con.commit()
    R.run("GT4")
    assert con.execute("SELECT count(*) FROM token_ledger WHERE NOT cache_hit").fetchone()[0] == before


def test_prompt_never_contains_event_rows_in_stored_plans(con):
    for (p,) in con.execute("SELECT prompt_text FROM strategy_plan"):
        for bad in ("ev_att_", "event_id", "seq_no", "mono_ms"):
            assert bad not in p


# ---- M8: plan vs actual on a short test, the cap check, and the profile update -------------------
SAMPLE = {"section_order": ["Maths", "Physics", "Chemistry"], "time_box_min": {"Maths": 2.7, "Physics": 1.08, "Chemistry": 0.67},
          "per_question_cap_min": 0.38, "review_min": 0.42, "endgame": "review5"}


def short_actual(**kw):
    a = {"totals": {}, "sections": {"Maths": {"time_min": 2.8}, "Physics": {"time_min": 1.1}, "Chemistry": {"time_min": 0.6}},
         "behaviour": {"nav_sections": ["Maths", "Physics", "Chemistry"], "n_over_5min": 0, "unused_min": 0.5}}
    a["behaviour"].update(kw)
    return a


def test_a_5_minute_plan_is_judged_on_5_minute_numbers_not_60_minute_ones():
    ok = follow.check_plan(SAMPLE, short_actual(), duration_min=5, max_q_min=0.40)
    assert ok["followed"] and all(ok["parts"].values())
    late = follow.check_plan(SAMPLE, short_actual(unused_min=0.1), duration_min=5, max_q_min=0.40)
    assert not late["followed"] and not late["parts"]["review"]            # the old fixed 5-minute review rule would have failed everyone


def test_cap_is_checked_against_the_longest_actual_question():
    assert follow.check_plan(SAMPLE, short_actual(), 5, max_q_min=0.41)["parts"]["cap"]          # within 10%
    assert not follow.check_plan(SAMPLE, short_actual(), 5, max_q_min=1.5)["parts"]["cap"]       # stayed 1.5 min on one question


def test_overrunning_a_box_by_more_than_the_slack_fails_boxes():
    a = short_actual(); a["sections"]["Maths"]["time_min"] = 4.5
    assert not follow.check_plan(SAMPLE, a, 5, 0.3)["parts"]["boxes"]


def test_plan_parts_map_to_the_insight_actions_they_stand_for():
    assert follow.PART_ROW["cap"][0] == "timebox" and follow.PART_ROW["review"][0] == "final_review"
    assert follow.PART_ROW["boxes"][3] == "time_management" and follow.PART_ROW["order"][1] is None


def test_apply_to_profile_sets_only_pending_actions_and_can_be_rolled_back(pg_con):
    c = pg_con
    c.execute("UPDATE behaviour_trait SET last_action='timebox:Maths', last_action_seq=1, action_followed=NULL WHERE student_id='s_1042' AND trait_id='overruns_hard_questions'")
    c.execute("UPDATE behaviour_trait SET last_action='final_review:GT1', last_action_seq=1, action_followed=TRUE WHERE student_id='s_1042' AND trait_id='late_rush'")
    done = follow.apply_to_profile(c, "s_1042", {"cap": True, "review": False, "boxes": True, "order": True}, 2)
    assert [d["row"] for d in done] == ["overruns_hard_questions"] and done[0]["followed"] is True      # late_rush was already judged: untouched
    assert c.execute("SELECT action_followed FROM behaviour_trait WHERE student_id='s_1042' AND trait_id='late_rush'").fetchone()[0] is True
    c.rollback()


@pytest.fixture
def pg_con():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except (psycopg.OperationalError, RuntimeError):
        pytest.skip("local Postgres not running")
    if not c.execute("SELECT 1 FROM behaviour_trait WHERE student_id='s_1042'").fetchone():
        pytest.skip("run the pipeline first")
    yield c
    c.rollback()
    c.close()


def test_an_action_given_by_this_same_test_is_not_judged_by_this_test(pg_con):
    c = pg_con
    c.execute("UPDATE behaviour_trait SET last_action='timebox:Maths', last_action_seq=2, action_followed=NULL WHERE student_id='s_1042' AND trait_id='overruns_hard_questions'")
    assert follow.apply_to_profile(c, "s_1042", {"cap": True, "review": True, "boxes": True, "order": True}, 2) == []     # seq 2 == this test
    assert [d["row"] for d in follow.apply_to_profile(c, "s_1042", {"cap": True, "review": True, "boxes": True, "order": True}, 3)] == ["overruns_hard_questions"]
    c.rollback()
