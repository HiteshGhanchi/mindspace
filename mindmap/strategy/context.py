"""Load the student model (numbers for the planner) and the prompt context (lines) from the tables.
Only Layer 2/3 tables are read: question/section/trait/skill/concept state, test summaries, headlines,
ruling-check aggregates. attempt_event, photos and past prompts are never touched."""
from __future__ import annotations

from mindmap.common.settings import rules

SECTION_ORDER = ["Physics", "Maths", "Chemistry"]
STYLE_NAMES = {"steps_shown": "shows steps", "checks_answer": "checks the answer", "diagram_used": "draws a diagram",
               "final_answer_boxed": "boxes the final answer", "problem_restated": "restates the problem",
               "units_tracked": "tracks units", "sign_care": "takes care with signs", "formula_stated": "states the formula"}


def load_model(con, sid: str, test_id: str) -> tuple[dict, dict]:
    cfg = rules()
    dur, kind = con.execute("SELECT duration_min, kind FROM test WHERE test_id=%s", (test_id,)).fetchone()
    qs = con.execute("SELECT question_id, section, concept, difficulty FROM question WHERE test_id=%s "
                     "ORDER BY length(question_id), question_id", (test_id,)).fetchall()
    ref = con.execute("SELECT t.test_id FROM test t WHERE t.status='taken' AND t.kind='mock' ORDER BY t.seq DESC LIMIT 1").fetchone()[0]
    typical = {s: m / 60 for s, m in con.execute(
        "SELECT q.section, sum(c.median_time_correct_s) FROM class_stat c JOIN question q USING (test_id, question_id) "
        "WHERE c.test_id=%s GROUP BY 1", (ref,))}
    class_acc = {s: a for s, a in con.execute(
        "SELECT q.section, avg(c.pct_correct)/100 FROM class_stat c JOIN question q USING (test_id, question_id) "
        "WHERE c.test_id=%s GROUP BY 1", (ref,))}
    secs = {}
    for s, acc, spd, conf in con.execute("SELECT section, accuracy, speed_ratio, confidence FROM section_profile "
                                         "WHERE student_id=%s", (sid,)):
        if conf > 0 and any(q[1] == s for q in qs):
            secs[s] = {"acc": float(acc), "speed": float(spd), "typical_min": float(typical[s]),
                       "class_acc": float(class_acc[s]), "conf": float(conf)}
    secs = {s: secs[s] for s in SECTION_ORDER if s in secs}
    traits = {t: float(v) for t, v in con.execute("SELECT trait_id, strength FROM behaviour_trait WHERE student_id=%s", (sid,))}
    by_concept = {}
    for qid, sec, concept, diff in qs:
        by_concept[concept] = (qid, diff)
    weak = [(c, float(v), st, seen) for c, v, st, seen in con.execute(
        "SELECT concept, mastery, status, times_seen FROM concept_state WHERE student_id=%s AND status IN ('open','recurring') "
        "AND mastery < %s ORDER BY mastery, times_seen DESC, concept LIMIT 8", (sid, cfg["profile"]["concept_problem_below"]))]
    m = {"duration": dur, "n_per_section": 10, "marks_correct": 4, "marks_wrong": -1, "sections": secs,
         "traits": traits, "weak_concepts": [w[0] for w in weak]}
    return m, {"qs": qs, "by_concept": by_concept, "weak": weak, "kind": kind}


def load_context(con, sid: str, test_id: str, m: dict, raw: dict) -> dict:
    cfg = rules()["strategy"]
    layout = []
    for s in SECTION_ORDER:
        ids = [int(q[0][1:]) for q in raw["qs"] if q[1] == s]
        if ids:
            layout.append((s, min(ids), max(ids)))
    layout = [(s, f"Q{lo}", f"Q{hi}") for s, lo, hi in layout]
    n_tests = con.execute("SELECT count(*) FROM profile_snapshot WHERE student_id=%s", (sid,)).fetchone()[0]
    n_tests = min(cfg["history_tests"], n_tests)

    trends = []
    rows = con.execute(
        "SELECT t.test_id, t.kind, s.totals, s.sections FROM test_summary s JOIN attempt a USING (attempt_id) "
        "JOIN test t USING (test_id) WHERE a.student_id=%s AND t.status='taken' ORDER BY t.seq DESC LIMIT %s",
        (sid, cfg["history_tests"])).fetchall()
    for tid, kind, tot, secs in reversed(rows):
        parts = " ".join(f"{k[:4]} {v['accuracy_pct']}% {v['time_min']}m" for k, v in secs.items())
        trends.append(f"{tid} {kind}: {tot['marks']}/{tot['max_marks']} marks, {parts}")

    sec_lines = []
    for s, d in m["sections"].items():
        sec_lines.append(f"{s}: acc {round(100 * d['acc'])}% (class {round(100 * d['class_acc'])}%), "
                         f"pace {d['speed']:.1f}x class")
    present = rules()["profile"]["trait_present_at"]
    habits = [f"habit {t} {st} {seen}/{n_tests}" for t, v, st, seen in con.execute(
        "SELECT trait_id, strength, status, times_seen FROM behaviour_trait WHERE student_id=%s AND strength >= %s "
        "AND status IN ('open','recurring') ORDER BY strength DESC, trait_id", (sid, present))]
    strengths = []
    best = sorted(m["sections"].items(), key=lambda kv: kv[1]["acc"] - kv[1]["class_acc"], reverse=True)
    ahead = [s for s, d in best if d["acc"] > d["class_acc"]][:2]
    good_skills = [k for k, v in con.execute("SELECT skill, score FROM skill_state WHERE student_id=%s AND score >= 0.8 "
                                             "AND times_seen = 0 AND confidence > 0 ORDER BY score DESC, skill LIMIT 2", (sid,))]
    if ahead or good_skills:
        strengths.append("strengths: " + ", ".join([f"{s} ahead of class" for s in ahead] + good_skills))
    style = []
    rates = con.execute(
        """SELECT k, avg((r.checks->>k)::int) FROM ai_ruling r JOIN attempt a USING (attempt_id) JOIN question_card c
           USING (attempt_id, question_id), unnest(ARRAY['checks_answer','diagram_used','steps_shown','final_answer_boxed']) k
           WHERE a.student_id=%s AND c.ai_used GROUP BY k ORDER BY 2, k""".replace("::int", "::boolean::int"), (sid,)).fetchall()
    if rates:
        lo, hi = rates[0], rates[-1]
        style.append(f"work style: {STYLE_NAMES[lo[0]]} in {round(100 * float(lo[1]))}% of ruled questions, "
                     f"{STYLE_NAMES[hi[0]]} in {round(100 * float(hi[1]))}%")

    hist = {}                                        # row -> [times judged not followed, times judged followed]
    for name, fol in con.execute(
            "SELECT j->>'row', (j->>'followed')::boolean FROM profile_snapshot p, jsonb_array_elements(p.snapshot->'judged') j "
            "WHERE p.student_id=%s", (sid,)):
        hist.setdefault(name, [0, 0])[1 if fol else 0] += 1

    def fix(name, act, fol):
        bad, good = hist.get(name, [0, 0])
        if bad and not good:
            return "fix not tried"
        if good:
            return "fix followed"
        return "no fix given" if not act else "fix pending"
    probs = []
    for kind, table, key in (("skill", "skill_state", "skill"), ("trait", "behaviour_trait", "trait_id")):
        for name, seen, st, act, fol in con.execute(
                f"SELECT {key}, times_seen, status, last_action, action_followed FROM {table} WHERE student_id=%s "
                f"AND status IN ('open','recurring') ORDER BY times_seen DESC, {key}", (sid,)):
            probs.append((seen, f"- {name} ({seen}/{n_tests}, {fix(name, act, fol)})"))
    probs.sort(key=lambda x: -x[0])
    weak = [f"- {c.replace('_', ' ')} {raw['by_concept'][c][0]}(d{raw['by_concept'][c][1]}): mastery {v:.2f}, {st}"
            for c, v, st, seen in raw["weak"] if c in raw["by_concept"]]
    heads = [f"{t}: {h}" for t, h in con.execute(
        "SELECT a.test_id, i.headline FROM test_insight i JOIN attempt a USING (attempt_id) JOIN test t USING (test_id) "
        "WHERE a.student_id=%s ORDER BY t.seq DESC LIMIT %s", (sid, cfg["history_tests"]))][::-1]
    return {"layout": layout, "n_tests": n_tests, "trends": trends, "sections_lines": sec_lines, "habits": habits,
            "strengths": strengths, "style": style, "problems": [p for _, p in probs], "weak": weak, "headlines": heads}
