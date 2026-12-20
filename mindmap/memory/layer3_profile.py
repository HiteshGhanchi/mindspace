"""Layer 3 profile (code only): a fixed-size, structured student model updated one test at a time.

Rows per student are fixed by the vocabularies, never by how many tests were taken:
  concept_state (30 concepts) + skill_state (5) + section_profile (3) + behaviour_trait (6) = 44 rows.
Per test, in order:
  1. decay every row's confidence (halves every 60 days since the previous applied test)
  2. judge the actions given after the previous test against THIS test (action_followed)
  3. blend each observed value: alpha = max(0.3, 1 / (confidence + 1)); confidence += gain
  4. repair status: new -> open -> recurring | improving -> resolved  (times_seen, met_streak)
  5. attach this test's insight actions to the row they are about; write a snapshot for the timeline
"""
from __future__ import annotations

import json
from collections import defaultdict

from psycopg.types.json import Jsonb

from mindmap.common import db
from mindmap.common.logging import get_logger
from mindmap.common.settings import rules
from mindmap.memory.traits import SKILLS, TRAITS, skill_obs, trait_obs

log = get_logger("layer3")

KINDS = {  # kind -> (table, key column, value column, neutral initial value)
    "concept": ("concept_state", "concept", "mastery", 0.5),
    "skill": ("skill_state", "skill", "score", 0.5),
    "trait": ("behaviour_trait", "trait_id", "strength", 0.0),
}
# insight action -> (row kind, fixed row name or None = use the action's target)
ACTION_ROW = {
    "practice_method": ("skill", "method_selection"), "recheck_signs": ("skill", "sign_care"),
    "drill_concept": ("concept", None), "timebox": ("trait", "overruns_hard_questions"),
    "no_blind_guess": ("trait", "fast_guessing"), "keep_first_answer": ("trait", "second_guessing"),
    "final_review": ("trait", "late_rush"),
}


# ---- pure rules ----------------------------------------------------------------------------------
def decay(conf: float, days: float) -> float:
    return conf * 0.5 ** (max(days, 0) / rules()["profile"]["confidence_half_life_days"])


def blend(value: float, conf: float, obs: float) -> tuple[float, float, float]:
    """Returns (new value, new confidence, alpha). A never-seen row has conf 0 -> alpha 1 -> value = obs."""
    p = rules()["profile"]
    alpha = max(p["alpha_floor"], 1 / (conf + 1))
    return alpha * obs + (1 - alpha) * value, min(p["confidence_cap"], conf + p["confidence_gain"]), alpha


def is_problem(kind: str, value: float) -> bool:
    p = rules()["profile"]
    return {"concept": value < p["concept_problem_below"], "skill": value < p["skill_problem_below"],
            "trait": value >= p["trait_present_at"]}[kind]


def next_status(prev: str, times_seen: int, streak: int, problem: bool) -> tuple[str, int, int]:
    """new = no problem recorded yet. A problem makes it open; the same problem again (or after a
    fix) is recurring. Tests without the problem count towards improving, then resolved."""
    need = rules()["profile"]["resolved_met_streak"]
    if problem:
        return ("open" if prev == "new" else "recurring"), times_seen + 1, 0
    if prev == "new":
        return "new", times_seen, 0
    streak += 1
    return ("resolved" if streak >= need else "improving"), times_seen, streak


def followed(action_id: str, target: str, ctx: dict) -> bool | None:
    """Did the student do what the previous insight asked, judged on this test? None = not measurable here."""
    pr = rules()["profile"]["trait_present_at"]
    if action_id == "practice_method":
        apps = [a for c, a in ctx["approaches"] if c == target and a]
        return any(a.endswith("_A1") for a in apps) if apps else None
    if action_id == "recheck_signs":
        v = ctx["sign_checks"].get(target)
        return all(v) if v else None
    if action_id == "timebox":
        s = ctx["sections"].get(target)
        return s["over_min"] <= 0.25 * s["typical_min"] if s and s["typical_min"] else None
    if action_id == "start_strongest":
        return ctx["first_section"] == target
    behaviour = {"no_blind_guess": "fast_guessing", "keep_first_answer": "second_guessing", "final_review": "late_rush"}
    if action_id in behaviour:                      # followed = the behaviour is absent in this test
        return ctx["trait_obs"][behaviour[action_id]] < pr
    return None                                      # drill_concept: effort is not observable


# ---- database ------------------------------------------------------------------------------------
def vocab(con) -> dict[str, list[str]]:
    return {"concept": [r[0] for r in con.execute("SELECT DISTINCT concept FROM question ORDER BY 1")],
            "skill": list(SKILLS), "trait": list(TRAITS)}


def init_profile(con, sid: str) -> None:
    for kind, names in vocab(con).items():
        table, key, val, init = KINDS[kind]
        con.cursor().executemany(
            f"INSERT INTO {table} (student_id, {key}, {val}, confidence) VALUES (%s,%s,%s,0) ON CONFLICT DO NOTHING",
            [(sid, n, init) for n in names])
    for sec in ("Physics", "Chemistry", "Maths"):
        con.execute("INSERT INTO section_profile (student_id, section, accuracy, speed_ratio, confidence) "
                    "VALUES (%s,%s,0,1,0) ON CONFLICT DO NOTHING", (sid, sec))


def load_rows(con, sid: str) -> dict:
    rows = {}
    for kind, (table, key, val, _) in KINDS.items():
        for r in con.execute(f"SELECT {key}, {val}, confidence, times_seen, met_streak, status, last_action, "
                             f"action_followed, last_action_seq, last_test_seq FROM {table} WHERE student_id=%s", (sid,)):
            rows[(kind, r[0])] = dict(zip(["value", "conf", "times_seen", "met_streak", "status", "last_action",
                                           "followed", "action_seq", "last_seq"], r[1:]))
    return rows


def load_context(con, attempt_id: str, test_id: str) -> dict:
    cols = ["totals", "sections", "concepts", "diagnoses", "behaviour"]
    summ = dict(zip(cols, con.execute(f"SELECT {', '.join(cols)} FROM test_summary WHERE attempt_id=%s",
                                      (attempt_id,)).fetchone()))
    actions = con.execute("SELECT actions, headline FROM test_insight WHERE attempt_id=%s", (attempt_id,)).fetchone()
    approaches = con.execute("SELECT q.concept, c.approach_id FROM question_card c JOIN question q "
                             "ON q.test_id=%s AND q.question_id=c.question_id WHERE c.attempt_id=%s",
                             (test_id, attempt_id)).fetchall()
    signs = defaultdict(list)
    for concept, ok in con.execute(
            "SELECT q.concept, (r.checks->>'sign_care')::boolean FROM ai_ruling r JOIN question_card c "
            "USING (attempt_id, question_id) JOIN question q ON q.test_id=%s AND q.question_id=r.question_id "
            "WHERE r.attempt_id=%s AND c.ai_used", (test_id, attempt_id)):
        signs[concept].append(ok)
    return {"summ": summ, "actions": actions[0] if actions else [], "headline": actions[1] if actions else None,
            "approaches": approaches, "sign_checks": dict(signs), "sections": summ["sections"],
            "first_section": summ["behaviour"]["first_section"], "trait_obs": trait_obs(summ)}


def apply_test(con, sid: str, test_id: str) -> dict:
    """Apply one test to one student's profile. Returns a small report."""
    seq, closes = con.execute("SELECT seq, window_closes_at FROM test WHERE test_id=%s", (test_id,)).fetchone()
    done = {r[0] for r in con.execute("SELECT t.seq FROM profile_snapshot p JOIN test t USING (test_id) "
                                      "WHERE p.student_id=%s", (sid,))}
    earlier = [r[0] for r in con.execute("SELECT t.seq FROM attempt a JOIN test t USING (test_id) WHERE a.student_id=%s "
                                         "AND t.seq < %s AND t.status='taken'", (sid, seq))]
    if set(earlier) - done:
        raise RuntimeError(f"{sid}: tests {sorted(set(earlier) - done)} must be applied before {test_id}")
    prev = con.execute("SELECT t.window_closes_at FROM profile_snapshot p JOIN test t USING (test_id) "
                       "WHERE p.student_id=%s AND t.seq < %s ORDER BY t.seq DESC LIMIT 1", (sid, seq)).fetchone()
    days = (closes - prev[0]).total_seconds() / 86400 if prev else 0.0
    attempt = con.execute("SELECT attempt_id FROM attempt WHERE student_id=%s AND test_id=%s", (sid, test_id)).fetchone()[0]
    ctx = load_context(con, attempt, test_id)
    init_profile(con, sid)
    rows = load_rows(con, sid)
    for r in rows.values():
        r["conf"] = decay(r["conf"], days)

    # 2. judge pending actions from earlier tests
    report = {"followed": [], "status_changes": []}
    for (kind, name), r in rows.items():
        if r["last_action"] and r["followed"] is None and (r["action_seq"] or 0) < seq:
            aid, _, target = r["last_action"].partition(":")
            f = followed(aid, target, ctx)
            if f is not None:
                r["followed"] = f
                report["followed"].append((kind, name, r["last_action"], f))

    # 3-4. observe, blend, repair status
    obs = {("concept", c): v["correct"] / v["attempted"] for c, v in ctx["summ"]["concepts"].items() if v["attempted"]}
    obs |= {("skill", k): v for k, v in skill_obs(ctx["summ"]).items()}
    obs |= {("trait", k): v for k, v in ctx["trait_obs"].items()}
    for key, o in obs.items():
        r = rows[key]
        before = r["status"]
        r["value"], r["conf"], _ = blend(r["value"], r["conf"], o)
        r["status"], r["times_seen"], r["met_streak"] = next_status(
            r["status"], r["times_seen"], r["met_streak"], is_problem(key[0], r["value"]))
        r["last_seq"] = seq
        if r["status"] != before:
            report["status_changes"].append((key[0], key[1], before, r["status"]))

    # 5. new actions from this test's insight
    for a in ctx["actions"]:
        kind, fixed = ACTION_ROW.get(a["action_id"], (None, None))
        name = fixed or a["target"]
        if kind and (kind, name) in rows:
            r = rows[(kind, name)]
            r["last_action"], r["followed"], r["action_seq"] = f"{a['action_id']}:{a['target']}", None, seq

    for (kind, name), r in rows.items():
        table, key, val, _ = KINDS[kind]
        con.execute(f"UPDATE {table} SET {val}=%s, confidence=%s, times_seen=%s, met_streak=%s, status=%s, "
                    f"last_action=%s, action_followed=%s, last_action_seq=%s, last_test_seq=%s, updated_at=now() "
                    f"WHERE student_id=%s AND {key}=%s",
                    (r["value"], r["conf"], r["times_seen"], r["met_streak"], r["status"], r["last_action"],
                     r["followed"], r["action_seq"], r["last_seq"], sid, name))
    # sections: blend accuracy and speed
    for name, s in ctx["summ"]["sections"].items():
        acc, spd, c = con.execute("SELECT accuracy, speed_ratio, confidence FROM section_profile WHERE student_id=%s "
                                  "AND section=%s", (sid, name)).fetchone()
        c = decay(c, days)
        o_acc = s["correct"] / s["attempted"] if s["attempted"] else None
        o_spd = s["time_min"] / s["typical_min"] if s["typical_min"] else None
        if o_acc is not None:
            acc, c2, _ = blend(acc, c, o_acc)
            spd = blend(spd, c, o_spd)[0] if o_spd is not None else spd
            c = c2
        con.execute("UPDATE section_profile SET accuracy=%s, speed_ratio=%s, confidence=%s, updated_at=now() "
                    "WHERE student_id=%s AND section=%s", (acc, spd, c, sid, name))
    snap = snapshot(con, sid, test_id, seq, ctx["headline"])
    snap["judged"] = [{"kind": k, "row": n, "action": a, "followed": f} for k, n, a, f in report["followed"]]
    snap["given"] = [{"action": a["action_id"], "target": a["target"]} for a in ctx["actions"]]
    con.execute("INSERT INTO profile_snapshot (student_id, test_id, snapshot) VALUES (%s,%s,%s) "
                "ON CONFLICT (student_id, test_id) DO UPDATE SET snapshot=EXCLUDED.snapshot", (sid, test_id, Jsonb(snap)))
    report["snapshot"] = snap
    return report


def snapshot(con, sid: str, test_id: str, seq: int, headline: str | None) -> dict:
    """Compact picture of the profile after this test (bounded by the vocabularies). Feeds the UI timeline,
    the 5-test trends and the strategy prompt; it is never grown by raw data."""
    rows = load_rows(con, sid)

    def view(kind):
        return {n: {"v": round(r["value"], 2), "c": round(r["conf"], 2), "st": r["status"], "seen": r["times_seen"],
                    "streak": r["met_streak"], "act": r["last_action"], "fol": r["followed"]}
                for (k, n), r in rows.items() if k == kind and (r["last_seq"] is not None or r["last_action"])}

    sections = {s: {"acc": round(a, 2), "spd": round(p, 2), "c": round(c, 2)} for s, a, p, c in con.execute(
        "SELECT section, accuracy, speed_ratio, confidence FROM section_profile WHERE student_id=%s", (sid,))}
    body = {"concepts": view("concept"), "skills": view("skill"), "traits": view("trait"), "sections": sections}
    n_rows = len(rows) + len(sections)
    return {"test": test_id, "seq": seq, "headline": headline, "rows": n_rows,
            "bytes": len(json.dumps(body, separators=(",", ":"))), **body}


def rebuild(con, sid: str, through_seq: int | None = None, include_test: str | None = None) -> None:
    """Wipe a student's profile and re-apply taken tests in order (used by --force and by tests)."""
    for t in ("concept_state", "skill_state", "behaviour_trait", "section_profile", "profile_snapshot"):
        con.execute(f"DELETE FROM {t} WHERE student_id=%s", (sid,))
    for (tid,) in con.execute("SELECT t.test_id FROM attempt a JOIN test t USING (test_id) WHERE a.student_id=%s "
                              "AND (t.status='taken' OR t.test_id=%s) AND (%s::int IS NULL OR t.seq <= %s::int) ORDER BY t.seq",
                              (sid, include_test, through_seq, through_seq)).fetchall():
        apply_test(con, sid, tid)


def run_bundle(test_id: str, attempt_ids: list[str]) -> int:
    n = 0
    with db.connect() as con:
        seq = con.execute("SELECT seq FROM test WHERE test_id=%s", (test_id,)).fetchone()[0]
        for sid, in con.execute("SELECT a.student_id FROM attempt a JOIN student s USING (student_id) "
                                "WHERE a.attempt_id = ANY(%s) AND NOT s.is_background ORDER BY 1", (attempt_ids,)).fetchall():
            if con.execute("SELECT 1 FROM profile_snapshot WHERE student_id=%s AND test_id=%s", (sid, test_id)).fetchone():
                rebuild(con, sid, seq, include_test=test_id)   # already applied: rebuild through this test (even if it is 'upcoming', like the demo test), never double-apply
            else:
                apply_test(con, sid, test_id)
            n += 1
        con.commit()
    return n
