"""Token proof: prompt size vs number of tests taken, for s_1042 over 10 tests.

naive    one prompt that dumps EVERY raw event of every test so far + EVERY past ruling (what you get
         without memory compression). Built from the real events/rulings for tests 1-4 and from the
         simulator (same persona, new seeds) for tests 5-10.
mindmap  the real insight prompt (AI call #2): Layer 2 summary lines + last headline. Tests 1-4 use the
         stored pipeline summaries; tests 5-10 run the same pure code (facts -> triage -> cards -> summary
         -> prompt builder) in memory on simulated attempts, with GT3 class medians as the baseline.
The strategy prompt (AI call #3) reads the fixed-size profile, so its size is bounded by the profile,
not by the number of tests: measured for the real student, and worst-cased in tests/strategy.
"""
from __future__ import annotations

import datetime as dt
import json
import random
import statistics
from collections import defaultdict

from mindmap.ai import tokens
from mindmap.analysis import s1_facts, s3_triage, s6_cards
from mindmap.common import db
from mindmap.memory import layer2_insight, layer2_summary
from seed import rulings as seed_rulings
from seed.catalog import SECTIONS, build_questions
from seed.personas import Q14_EXCESS_S, persona_params
from seed.sim import simulate_attempt

SID, N_TESTS, REAL = "s_1042", 10, ("GT1", "GT2", "HW1", "GT3")
NAIVE_INSTRUCTIONS = ("Here is every event and every rough-work ruling for this student's tests so far. "
                      "Write feedback for the latest test.\n")


def _lines(rows) -> str:
    return "\n".join(json.dumps(r, separators=(",", ":")) for r in rows)


def real_tests(con) -> list[dict]:
    out = []
    for tid, aid in con.execute("SELECT a.test_id, a.attempt_id FROM attempt a JOIN test t USING (test_id) "
                                "WHERE a.student_id=%s AND t.status='taken' ORDER BY t.seq", (SID,)).fetchall():
        ev = [{"event_id": e, "attempt_id": aid, "seq_no": s, "client_ts": ts.isoformat(), "mono_ms": m, "type": t,
               "question_id": q, "payload": p} for e, s, ts, m, t, q, p in con.execute(
            "SELECT event_id, seq_no, client_ts, mono_ms, type, question_id, payload FROM attempt_event "
            "WHERE attempt_id=%s ORDER BY seq_no", (aid,))]
        rul = [{"q": q, "approach_id": a, "error_type": et, "error_step": es, "checks": ch, "confidence": cf}
               for q, a, et, es, ch, cf in con.execute(
            "SELECT question_id, approach_id, error_type, error_step, checks, confidence FROM ai_ruling WHERE attempt_id=%s", (aid,))]
        cols = ["totals", "sections", "concepts", "diagnoses", "time_sinks", "behaviour", "wrong_items"]
        summ = dict(zip(cols, con.execute(f"SELECT {', '.join(cols)} FROM test_summary WHERE attempt_id=%s", (aid,)).fetchone()))
        pt, head = con.execute("SELECT prompt_tokens, headline FROM test_insight WHERE attempt_id=%s", (aid,)).fetchone()
        out.append({"test": tid, "events": ev, "rulings": rul, "summary": summ, "real_prompt_tokens": pt,
                    "headline": head, "source": "pipeline"})
    return out


def simulate_tests(con, n: int) -> list[dict]:
    """Extra tests for the same persona, run through the real pure functions in memory."""
    qs = build_questions("GT3", ["Physics", "Maths", "Chemistry"])
    keys = {q["question_id"]: q["answer_key"] for q in qs}
    cstat = {q: {"median_s": m, "pct_correct": p} for q, m, p in con.execute(
        "SELECT question_id, median_time_correct_s, pct_correct FROM class_stat WHERE test_id='GT3'")}
    timing, labels, spec = defaultdict(dict), {}, {}
    for q, a, m in con.execute("SELECT question_id, approach_id, median_time_s FROM approach_timing WHERE test_id='GT3'"):
        timing[q][a] = m
    for q, a, lab, sp in con.execute("SELECT question_id, approach_id, label, is_specified FROM approach WHERE test_id='GT3'"):
        labels[a] = lab
        if sp:
            spec[q] = a
    marks = {q["question_id"]: (4, -1) for q in qs}
    a1_med = json.load(open("seed/out/reference.json"))["q14_class_a1_median_s"]["GT3"]
    out, prev = [], None
    for k in range(1, n + 1):
        rng = random.Random(f"{SID}-sim{k}")
        res = simulate_attempt(f"att_sim{k}", {"test_id": "GT3", "duration_min": 60}, qs,
                               persona_params(SID, "GT3"), rng, dt.datetime(2027, 1, k),
                               {"Q14": {"approach": "A2", "time": a1_med + Q14_EXCESS_S["GT3"], "correct": True}})
        facts = {f["question_id"]: f for f in s1_facts.compute_facts(
            [{"type": e["type"], "question_id": e["question_id"], "payload": e["payload"], "mono_ms": e["mono_ms"]}
             for e in res["events"]], keys)}
        tri, cards, rul = {}, {}, []
        for q in qs:
            qid, f, tr = q["question_id"], facts[q["question_id"]], res["truth"].get(q["question_id"])
            t = s3_triage.classify(f, cstat[qid]["median_s"], True)
            tri[qid] = t
            ruling = None
            if t["selected"] and tr and tr["answer"] is not None:
                ruling = seed_rulings.synth(f"att_sim{k}", qid, tr)
                rul.append({"q": qid, **ruling})
            cards[qid] = s6_cards.decide({"question_id": qid, "section": q["section"], "concept": q["concept"]}, f, t,
                                         cstat[qid]["median_s"], ruling, timing[qid], labels, spec[qid])
        summ = layer2_summary.compute({"duration_min": 60}, [{"question_id": q["question_id"], "section": q["section"],
                                      "concept": q["concept"], "marks_correct": 4, "marks_wrong": -1} for q in qs],
                                      facts, cards, cstat)
        head = layer2_insight.draft_insight(f"T{k + 4}", summ, layer2_insight.build_prompt(
            {"test_id": f"T{k + 4}", "kind": "mock"}, summ, prev)[2], prev)["headline"]
        out.append({"test": f"T{k + 4}", "events": res["events"], "rulings": rul, "summary": summ, "headline": head,
                    "real_prompt_tokens": None, "source": "simulated"})
        prev = head
    return out


def mindmap_tokens(summ: dict, test_id: str, prev: str | None) -> int:
    system, user, _ = layer2_insight.build_prompt({"test_id": test_id, "kind": "mock"}, summ, prev)
    return tokens.count_text(system) + tokens.count_text(user)


def series() -> list[dict]:
    with db.connect() as con:
        tests = real_tests(con)
        tests += simulate_tests(con, N_TESTS - len(tests))
    rows, ev_cum, ru_cum, prev = [], [], [], None
    for i, t in enumerate(tests, 1):
        ev_cum += t["events"]
        ru_cum += t["rulings"]
        naive = tokens.count_text(NAIVE_INSTRUCTIONS) + tokens.count_text(_lines(ev_cum)) + tokens.count_text(_lines(ru_cum))
        mm = mindmap_tokens(t["summary"], t["test"], prev)
        prev = t["headline"]
        rows.append({"n_tests": i, "test": t["test"], "source": t["source"], "naive": naive, "mindmap": mm,
                     "events_total": len(ev_cum), "rulings_total": len(ru_cum), "stored_prompt_tokens": t["real_prompt_tokens"]})
    return rows


def strategy_tokens() -> int | None:
    with db.connect() as con:
        r = con.execute("SELECT prompt_tokens FROM strategy_plan WHERE student_id=%s", (SID,)).fetchone()
    return r[0] if r else None
