"""M9 guards: blending, decay, repair statuses, trait rules, action judging, fixed profile size."""
import pytest

from mindmap.memory import layer3_profile as L3
from mindmap.memory.traits import SKILLS, TRAITS, skill_obs, trait_obs


# ---- blending and decay ---------------------------------------------------------------------------
def test_first_observation_replaces_the_neutral_prior():
    v, c, a = L3.blend(0.5, 0.0, 0.0)
    assert (v, c, a) == (0.0, 1.0, 1.0)


def test_alpha_is_one_over_confidence_plus_one_with_a_floor():
    assert L3.blend(0.0, 1.0, 1.0)[2] == pytest.approx(0.5)
    assert L3.blend(0.0, 2.0, 1.0)[2] == pytest.approx(0.3333, abs=1e-3)
    assert L3.blend(0.0, 7.0, 1.0)[2] == 0.3                      # floor: old evidence never freezes the row
    assert L3.blend(0.2, 7.0, 1.0)[0] == pytest.approx(0.3 * 1 + 0.7 * 0.2)


def test_confidence_halves_every_60_days_and_is_capped():
    assert L3.decay(4.0, 60) == pytest.approx(2.0)
    assert L3.decay(4.0, 120) == pytest.approx(1.0)
    assert L3.decay(4.0, 0) == 4.0
    c = 0.0
    for _ in range(30):
        _, c, _ = L3.blend(0.5, c, 1.0)
    assert c == 8.0


# ---- repair status machine ------------------------------------------------------------------------
def walk(problems, start="new"):
    st, seen, streak, out = start, 0, 0, []
    for p in problems:
        st, seen, streak = L3.next_status(st, seen, streak, p)
        out.append(st)
    return out, seen


def test_status_path_open_improving_resolved():
    assert walk([True, False, False])[0] == ["open", "improving", "resolved"]


def test_same_problem_again_is_recurring_and_a_regression_after_a_fix_too():
    assert walk([True, True, True])[0] == ["open", "recurring", "recurring"]
    out, seen = walk([True, False, True])
    assert out == ["open", "improving", "recurring"] and seen == 2


def test_never_a_problem_stays_new_and_resolved_stays_resolved():
    assert walk([False, False])[0] == ["new", "new"]
    assert walk([True, False, False, False])[0][-1] == "resolved"


def test_problem_thresholds_by_kind():
    assert L3.is_problem("concept", 0.49) and not L3.is_problem("concept", 0.5)
    assert L3.is_problem("trait", 0.5) and not L3.is_problem("trait", 0.49)
    assert L3.is_problem("skill", 0.1)


# ---- traits and skills ----------------------------------------------------------------------------
def summ(**kw):
    s = {"totals": {"attempted": 30, "skipped": 0, "duration_min": 60},
         "sections": {"Maths": {"over_min": 0.0}},
         "diagnoses": {},
         "behaviour": {"n_over_5min": 0, "n_fast_wrong": 0, "n_right_to_wrong": 0, "unused_min": 0.0,
                       "late": {"n": 0, "avg_s": None, "early_avg_s": None, "acc_pct": None, "early_acc_pct": None}}}
    for k, v in kw.items():
        s[k].update(v) if isinstance(v, dict) else s.__setitem__(k, v)
    return s


def test_vocabularies_are_fixed_and_complete():
    o = trait_obs(summ())
    assert set(o) == set(TRAITS) and set(skill_obs(summ())) == set(SKILLS)
    assert all(v == 0.0 for v in o.values()) and all(v == 1.0 for v in skill_obs(summ()).values())


def test_trait_rules():
    assert trait_obs(summ(behaviour={"n_over_5min": 1}))["overruns_hard_questions"] == 0
    assert trait_obs(summ(behaviour={"n_over_5min": 3}))["overruns_hard_questions"] == 0.75
    assert trait_obs(summ(behaviour={"n_fast_wrong": 2}))["fast_guessing"] == 0
    assert trait_obs(summ(behaviour={"n_fast_wrong": 6}))["fast_guessing"] == 1.0
    rush = {"late": {"n": 12, "avg_s": 24, "early_avg_s": 171, "acc_pct": 25, "early_acc_pct": 61}}
    assert trait_obs(summ(behaviour=rush))["late_rush"] == pytest.approx(1 - 24 / 171)
    calm = {"late": {"n": 12, "avg_s": 150, "early_avg_s": 171, "acc_pct": 60, "early_acc_pct": 61}}
    assert trait_obs(summ(behaviour=calm))["late_rush"] == 0
    assert trait_obs(summ(totals={"skipped": 3}))["leaves_unattempted"] == 0.5


def test_skill_rules():
    o = skill_obs(summ(diagnoses={"sign_error": 1, "inefficient_method": 2, "changed_right_to_wrong": 1,
                                  "calculation_error": 9}, sections={"Maths": {"over_min": 15.0}}))
    assert o["sign_care"] == 0 and o["method_selection"] == 0 and o["answer_review"] == 0.5
    assert o["calculation_accuracy"] == 0.0 and o["time_management"] == 0.0


# ---- action judging -------------------------------------------------------------------------------
def ctx(**kw):
    c = {"approaches": [], "sign_checks": {}, "sections": {}, "first_section": "Maths",
         "trait_obs": {t: 0.0 for t in TRAITS}}
    c.update(kw)
    return c


def test_practice_method_followed_only_when_the_specified_approach_was_used():
    assert L3.followed("practice_method", "definite_integrals", ctx(approaches=[("definite_integrals", "Q14_A2")])) is False
    assert L3.followed("practice_method", "definite_integrals", ctx(approaches=[("definite_integrals", "Q14_A1")])) is True
    assert L3.followed("practice_method", "definite_integrals", ctx(approaches=[("definite_integrals", None)])) is None
    assert L3.followed("practice_method", "definite_integrals", ctx()) is None                # not in this test


def test_other_actions():
    assert L3.followed("recheck_signs", "ibp", ctx(sign_checks={"ibp": [True, True]})) is True
    assert L3.followed("recheck_signs", "ibp", ctx(sign_checks={"ibp": [True, False]})) is False
    assert L3.followed("timebox", "Maths", ctx(sections={"Maths": {"over_min": 2.0, "typical_min": 20.0}})) is True
    assert L3.followed("timebox", "Maths", ctx(sections={"Maths": {"over_min": 9.0, "typical_min": 20.0}})) is False
    assert L3.followed("start_strongest", "Physics", ctx()) is False
    bad = {t: 0.0 for t in TRAITS} | {"fast_guessing": 0.8}
    assert L3.followed("no_blind_guess", "GT1", ctx(trait_obs=bad)) is False
    assert L3.followed("drill_concept", "x", ctx()) is None


# ---- DB: real profiles ----------------------------------------------------------------------------
@pytest.fixture
def con():
    import psycopg
    from mindmap.common import db
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running")
    if not c.execute("SELECT 1 FROM profile_snapshot LIMIT 1").fetchone():
        pytest.skip("run `make analyze` first")
    yield c
    c.close()


def snaps(con, sid):
    return {t: s for t, s in con.execute("SELECT test_id, snapshot FROM profile_snapshot WHERE student_id=%s", (sid,))}


def test_profile_size_is_fixed_across_tests_and_students(con):
    for sid in ("s_1042", "s_2077", "s_3110"):
        s = snaps(con, sid)
        assert [s[t]["rows"] for t in ("GT1", "GT2", "HW1", "GT3")] == [44] * 4
        sizes = [s[t]["bytes"] for t in ("GT1", "GT2", "HW1", "GT3")]
        assert max(sizes) < 6000                                                   # bounded, not growing per test
    for table, n in (("concept_state", 30), ("skill_state", 5), ("section_profile", 3), ("behaviour_trait", 6)):
        assert {c for _, c in con.execute(f"SELECT student_id, count(*) FROM {table} GROUP BY 1")} == {n}


def test_improver_resolves_the_scripted_weak_concepts(con):
    for concept in ("rotational_motion", "thermodynamics", "electrochemistry"):
        path = [snaps(con, "s_3110")[t]["concepts"][concept]["st"] for t in ("GT1", "GT2", "HW1", "GT3")]
        assert path == ["open", "improving", "improving", "resolved"], (concept, path)


def test_overrunner_recurs_and_does_not_follow_actions(con):
    s = snaps(con, "s_1042")
    for kind, name in (("skills", "method_selection"), ("skills", "sign_care"), ("traits", "overruns_hard_questions")):
        assert s["GT3"][kind][name]["st"] == "recurring" and s["GT3"][kind][name]["seen"] == 4
    judged = [j for t in ("GT2", "HW1", "GT3") for j in s[t]["judged"]]
    assert judged and not any(j["followed"] for j in judged)


def test_applying_out_of_order_is_refused(con):
    from mindmap.memory.layer3_profile import apply_test
    con.execute("DELETE FROM profile_snapshot WHERE student_id='s_2077' AND test_id='GT2'")
    with pytest.raises(RuntimeError, match="must be applied before"):
        apply_test(con, "s_2077", "HW1")
    con.rollback()


def test_rebuilding_a_profile_keeps_a_test_that_is_not_taken_yet(con):
    """Re-running the analysis of the 5-minute demo test (status 'upcoming') used to delete the whole profile and re-apply nothing."""
    from mindmap.memory.layer3_profile import rebuild
    con.execute("UPDATE test SET status='upcoming' WHERE test_id='GT3'")
    rebuild(con, "s_3110", 4, include_test="GT3")
    got = [r[0] for r in con.execute("SELECT t.test_id FROM profile_snapshot p JOIN test t USING (test_id) WHERE p.student_id='s_3110' ORDER BY t.seq")]
    assert got == ["GT1", "GT2", "HW1", "GT3"]
    assert con.execute("SELECT count(*) FROM concept_state WHERE student_id='s_3110' AND confidence>0").fetchone()[0] > 0
    con.rollback()
    con.close()
