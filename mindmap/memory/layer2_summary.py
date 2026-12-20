"""Layer 2 test summary (code only): one compact record per attempt, built from question cards + facts.

Stored in full (totals, sections, concepts, diagnosis counts, >= 5 time sinks, behaviour facts), but only
a capped slice of it is ever turned into prompt lines (see layer2_insight.build_prompt).
"""
from __future__ import annotations

from collections import Counter, defaultdict

from psycopg.types.json import Jsonb

from mindmap.common import db
from mindmap.common.settings import rules


def _min(sec: float) -> float:
    return round(sec / 60, 1)


def compute(test: dict, qs: list[dict], facts: dict, cards: dict, cstat: dict) -> dict:
    """Pure function.
    test: {duration_min}; qs: [{question_id, section, concept, marks_correct, marks_wrong}];
    facts[q]: {time_sec, status, visit_order, change_direction}; cards[q]: {diagnosis, minutes_saveable, card};
    cstat[q]: {median_s, pct_correct}."""
    ts = rules()["time_sinks"]
    sec: dict[str, dict] = {}
    con: dict[str, dict] = defaultdict(lambda: {"attempted": 0, "correct": 0, "wrong": 0, "time_s": 0, "errors": Counter()})
    tot = Counter()
    marks = max_marks = 0
    sinks, wrong_items = [], []
    for q in qs:
        qid = q["question_id"]
        f, c = facts[qid], cards[qid]
        s = sec.setdefault(q["section"], {"questions": 0, "attempted": 0, "correct": 0, "wrong": 0, "marks": 0,
                                          "time_s": 0, "typical_s": 0, "class_acc": []})
        s["questions"] += 1
        max_marks += q["marks_correct"]
        s["time_s"] += f["time_sec"]
        m = cstat.get(qid, {})
        if m.get("pct_correct") is not None:
            s["class_acc"].append(m["pct_correct"])
        if f["time_sec"] > 0:                      # class-typical time only for questions the student spent time on
            s["typical_s"] += m.get("median_s") or 0
        k = con[q["concept"]]
        k["time_s"] += f["time_sec"]
        if f["status"] == "skipped":
            tot["skipped"] += 1
        else:
            s["attempted"] += 1
            k["attempted"] += 1
            tot["attempted"] += 1
            if f["status"] == "correct":
                s["correct"] += 1
                k["correct"] += 1
                tot["correct"] += 1
                s["marks"] += q["marks_correct"]
                marks += q["marks_correct"]
            else:
                s["wrong"] += 1
                k["wrong"] += 1
                tot["wrong"] += 1
                s["marks"] += q["marks_wrong"]
                marks += q["marks_wrong"]
                err = (c["card"].get("ai") or {}).get("error_type") if c["card"].get("ai") else c["diagnosis"]
                k["errors"][err or c["diagnosis"]] += 1
                wrong_items.append({"q": qid, "concept": q["concept"], "section": q["section"],
                                    "diagnosis": c["diagnosis"], "time_min": _min(f["time_sec"]),
                                    "line": c["card"]["line"]})
        med = m.get("median_s")
        if med and f["time_sec"] > 0:
            excess = f["time_sec"] - med
            qualifies = excess >= ts["excess_min_abs_min"] * 60 or (
                f["time_sec"] >= ts["excess_ratio"] * med and excess >= ts["excess_ratio_min_excess_min"] * 60)
            if excess > 0:
                saveable = c["minutes_saveable"] if c["diagnosis"] == "inefficient_method" else _min(excess)
                sinks.append({"q": qid, "section": q["section"], "concept": q["concept"], "time_s": f["time_sec"],
                              "median_s": med, "excess_s": excess, "diagnosis": c["diagnosis"], "cost_min": saveable,
                              "qualifies": qualifies, "line": c["card"]["line"], "status": f["status"]})
    sinks.sort(key=lambda x: -x["excess_s"])
    qualifying = [s for s in sinks if s["qualifies"]]
    stored = qualifying if len(qualifying) >= ts["store_min"] else sinks[:ts["store_min"]]

    for s in sec.values():
        s["accuracy_pct"] = round(100 * s["correct"] / s["attempted"]) if s["attempted"] else 0
        s["time_min"], s["typical_min"] = _min(s["time_s"]), _min(s["typical_s"])
        s["over_min"] = max(0.0, round(s["time_min"] - s["typical_min"], 1))
        s["class_acc_pct"] = round(sum(s["class_acc"]) / len(s["class_acc"])) if s["class_acc"] else None
        del s["class_acc"], s["time_s"], s["typical_s"]
    concepts = {k: {"attempted": v["attempted"], "correct": v["correct"], "wrong": v["wrong"],
                    "time_min": _min(v["time_s"]), "errors": dict(v["errors"])} for k, v in con.items()}

    # behaviour facts (inputs for the Layer 3 trait rules)
    visited = sorted((facts[q["question_id"]]["visit_order"], q) for q in qs if facts[q["question_id"]]["visit_order"])
    t, late_cut, late, early = 0, test["duration_min"] * 60 - 600, [], []
    nav_sections = []
    for _, q in visited:
        f = facts[q["question_id"]]
        (late if t >= late_cut else early).append(f)
        t += f["time_sec"]
        if q["section"] not in nav_sections:
            nav_sections.append(q["section"])

    def acc(fs):
        a = [x for x in fs if x["status"] != "skipped"]
        return round(100 * sum(x["status"] == "correct" for x in a) / len(a)) if a else None

    def avg(fs):
        return round(sum(x["time_sec"] for x in fs) / len(fs)) if fs else None

    behaviour = {
        "first_section": nav_sections[0] if nav_sections else None, "nav_sections": nav_sections,
        "n_over_5min": sum(1 for q in qs if facts[q["question_id"]]["time_sec"] > 300),
        "n_fast_wrong": sum(1 for q in qs if facts[q["question_id"]]["status"] == "wrong"
                            and cards[q["question_id"]]["card"].get("ratio") is not None
                            and cards[q["question_id"]]["card"]["ratio"] <= rules()["triage"]["fast_ratio_max"]),
        "n_right_to_wrong": sum(1 for q in qs if facts[q["question_id"]]["change_direction"] == "right_to_wrong"),
        "late": {"n": len(late), "avg_s": avg(late), "acc_pct": acc(late), "early_avg_s": avg(early),
                 "early_acc_pct": acc(early)},
        "unused_min": max(0.0, round(test["duration_min"] - _min(t), 1)), "time_used_min": _min(t),
    }
    totals = {"questions": len(qs), "attempted": tot["attempted"], "correct": tot["correct"], "wrong": tot["wrong"],
              "skipped": tot["skipped"], "marks": marks, "max_marks": max_marks, "duration_min": test["duration_min"],
              "accuracy_pct": round(100 * tot["correct"] / tot["attempted"]) if tot["attempted"] else 0,
              "saveable_min": round(sum(c["minutes_saveable"] for c in cards.values()), 1)}
    diag = dict(Counter(c["diagnosis"] for c in cards.values()))
    wrong_items.sort(key=lambda w: -w["time_min"])
    return {"totals": totals, "sections": sec, "concepts": concepts, "diagnoses": diag,
            "time_sinks": stored, "behaviour": behaviour, "wrong_items": wrong_items[:12]}


def run_bundle(test_id: str, attempt_ids: list[str]) -> int:
    with db.connect() as con:
        dur = con.execute("SELECT duration_min FROM test WHERE test_id=%s", (test_id,)).fetchone()[0]
        qs = [dict(zip(["question_id", "section", "concept", "marks_correct", "marks_wrong"], r)) for r in con.execute(
            "SELECT question_id, section, concept, marks_correct, marks_wrong FROM question WHERE test_id=%s "
            "ORDER BY length(question_id), question_id", (test_id,))]
        cstat = {q: {"median_s": m, "pct_correct": p} for q, m, p in con.execute(
            "SELECT question_id, median_time_correct_s, pct_correct FROM class_stat WHERE test_id=%s", (test_id,))}
        facts, cards = defaultdict(dict), defaultdict(dict)
        for a, q, t, st, vo, dr in con.execute(
                "SELECT attempt_id, question_id, time_sec, status, visit_order, change_direction FROM question_fact "
                "WHERE attempt_id = ANY(%s)", (attempt_ids,)):
            facts[a][q] = {"time_sec": t, "status": st, "visit_order": vo, "change_direction": dr}
        for a, q, d, sv, card in con.execute("SELECT attempt_id, question_id, diagnosis, minutes_saveable, card "
                                             "FROM question_card WHERE attempt_id = ANY(%s)", (attempt_ids,)):
            cards[a][q] = {"diagnosis": d, "minutes_saveable": sv, "card": card}
        rows = []
        for a in attempt_ids:
            s = compute({"duration_min": dur}, qs, facts[a], cards[a], cstat)
            rows.append((a, Jsonb(s["totals"]), Jsonb(s["sections"]), Jsonb(s["concepts"]), Jsonb(s["diagnoses"]),
                         Jsonb(s["time_sinks"]), Jsonb(s["behaviour"]), Jsonb(s["wrong_items"])))
        con.cursor().executemany(
            """INSERT INTO test_summary (attempt_id, totals, sections, concepts, diagnoses, time_sinks, behaviour,
                                         wrong_items)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (attempt_id) DO UPDATE SET totals=EXCLUDED.totals,
               sections=EXCLUDED.sections, concepts=EXCLUDED.concepts, diagnoses=EXCLUDED.diagnoses,
               time_sinks=EXCLUDED.time_sinks, behaviour=EXCLUDED.behaviour,
               wrong_items=EXCLUDED.wrong_items""", rows)
        con.commit()
    return len(rows)
