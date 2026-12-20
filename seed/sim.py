"""Telemetry simulator: one attempt -> ordered client events + ground truth.

All randomness comes from the rng passed in, so output is deterministic.
Durations are whole seconds so S1 sums and medians are exact integers.
"""
from __future__ import annotations

import datetime as dt
import random

from .catalog import SIGN_ERR_ANSWER

BASE = {1: 45, 2: 60, 3: 85, 4: 115, 5: 150}           # seconds by difficulty
SEC_MULT = {"Physics": 1.0, "Maths": 1.2, "Chemistry": 0.8}
APPR_MULT = {"A1": 0.75, "A2": 1.0, "A3": 1.25, "OTHER": 1.1}
Q14_TIME = {"A1": 180, "A2": 330, "A3": 420, "OTHER": 300}  # king's property is the fast way
DEFAULT_W = {"A1": 0.4, "A2": 0.3, "A3": 0.2, "OTHER": 0.1}
Q14_W = {"A1": 0.45, "A2": 0.25, "A3": 0.2, "OTHER": 0.1}


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _base_time(q: dict, suffix: str) -> float:
    if q["concept"] == "definite_integrals":
        return Q14_TIME[suffix]
    return BASE[q["difficulty"]] * SEC_MULT[q["section"]] * APPR_MULT[suffix]


def _wrong_answer(q: dict, rng: random.Random) -> str:
    if q["qtype"] == "MCQ":
        return rng.choice([c for c in "ABCD" if c != q["answer_key"]])
    k = int(q["answer_key"])
    a = max(0, k + rng.choice([-3, -2, -1, 1, 2, 3, 10]))
    return str(a if a != k else k + 1)


def _random_answer(q: dict, rng: random.Random) -> str:
    return rng.choice("ABCD") if q["qtype"] == "MCQ" else str(rng.randint(0, 99))


def simulate_attempt(attempt_id: str, test: dict, qs: list[dict], p: dict, rng: random.Random,
                     start_epoch: dt.datetime, overrides: dict | None = None,
                     gap: tuple[int, int] | None = None) -> dict:
    overrides = overrides or {}
    budget = test["duration_min"] * 60
    by_id = {q["question_id"]: q for q in qs}
    sec_order = [s for s in p["section_order"] if any(q["section"] == s for q in qs)]
    order = [q for s in sec_order for q in qs if q["section"] == s]

    raw: list[tuple[int, int, str, str | None, dict]] = []  # (t_ms, order, type, qid, payload)

    def ev(t: int, typ: str, qid: str | None = None, payload: dict | None = None):
        raw.append((t * 1000, len(raw), typ, qid, payload or {}))

    truth: dict[str, dict] = {}
    total_time: dict[str, int] = {}
    visits: dict[str, int] = {}

    ev(0, "attempt_started", None, {"device": "android", "app_version": "1.4.2"})

    def brief_visit(q, t):
        d = rng.randint(4, 14)
        ev(t, "question_entered", q["question_id"])
        ev(t + d, "question_left", q["question_id"])
        total_time[q["question_id"]] = total_time.get(q["question_id"], 0) + d
        visits[q["question_id"]] = visits.get(q["question_id"], 0) + 1
        return t + d

    def solve_visit(q, t, first_solve_scale=1.0):
        qid, sec, d = q["question_id"], q["section"], q["difficulty"]
        ov = overrides.get(qid, {})
        rush = bool(p.get("rush")) and t > budget - 600
        weak_pen, weak_time = p["weak"].get(q["concept"], (0.0, 1.0))
        suffix, stuck, abandon, guess = None, False, False, False

        if "time" not in ov and rng.random() < p["guess_prob"] * (0.6 + 0.2 * d):
            guess = True
            time = rng.randint(6, 16)
            answer = _random_answer(q, rng)
            correct = answer == q["answer_key"]
            etype, estep = ("none", None) if correct else ("guess", None)
        else:
            weights = Q14_W if q["concept"] == "definite_integrals" else DEFAULT_W
            suffix = ov.get("approach") or p["force_approach"].get(q["concept"]) \
                or rng.choices(list(weights), weights=list(weights.values()))[0]
            time = _base_time(q, suffix) * p["speed"] * weak_time * rng.lognormvariate(0, 0.25)
            if sec == "Maths" and d >= 4 and "time" not in ov and rng.random() < p["stick_prob"]:
                time *= p["stick_mult"]
                stuck = True
            if rush:
                time *= 0.3
            time = int(round(time * first_solve_scale))
            pc = clamp(p["acc"][sec] + 0.1 * (3 - d) - weak_pen - (0.25 if rush else 0), 0.03, 0.97)
            abandon = stuck and rng.random() < p["abandon_prob"]
            correct = ov["correct"] if "correct" in ov else rng.random() < pc
            etype, estep, answer = "none", None, q["answer_key"]
            if abandon:
                answer, correct = None, None
            elif q["concept"] == "integration_by_parts" and "correct" not in ov \
                    and rng.random() < p["ibp_sign_error"]:
                answer, correct, etype, estep = SIGN_ERR_ANSWER[test["test_id"]], False, "sign_error", 2
            elif not correct:
                answer = _wrong_answer(q, rng)
                etype = rng.choices(list(p["error_mix"]), weights=list(p["error_mix"].values()))[0]
                estep = rng.randint(1, 3)
        if "time" in ov:
            time = ov["time"]
        time = min(time, budget - t - 1)
        if time < 5:
            return t, False

        # answer ops: list of (fraction, type, payload)
        ops: list[tuple[float, str, dict]] = []
        answers: list[str] = []
        if answer is not None:
            answers = [answer]
            if not guess and not ov and etype == "none" and rng.random() < p["r2w"]:
                answers = [answer, _wrong_answer(q, rng)]          # right -> wrong
                correct, etype, estep = False, "second_guessing", None
            elif not guess and not ov and etype in ("concept", "calculation", "careless") and rng.random() < p["w2r"]:
                answers = [answer, q["answer_key"]]                # wrong -> right
                correct, etype, estep = True, "none", None
            for a in answers:
                ops.append((0.0, "answer_set", {"answer": a}))
            if len(answers) == 1 and rng.random() < 0.04:
                ops.insert(0, (0.0, "answer_set", {"answer": _random_answer(q, rng)}))
                ops.insert(1, (0.0, "answer_cleared", {}))
            fr = sorted(rng.uniform(0.35, 0.95) for _ in ops)
            ops = [(f, t_, pl) for f, (_, t_, pl) in zip(fr, ops)]
        if rng.random() < p["mark_prob"] * (2 if correct is False else 1):
            ops.append((0.97, "marked_for_review", {}))
        if not ov and rng.random() < 0.03:
            bg_at = max(1, int(time * 0.4))
            extra = rng.randint(10, 40)
            ev(t + bg_at, "app_backgrounded", qid)
            ev(t + bg_at + extra, "app_foregrounded", qid)
            time += extra
        ev(t, "question_entered", qid)
        for f, typ, pl in sorted(ops, key=lambda o: o[0]):
            ev(t + max(1, min(time - 1, int(time * f))), typ, qid, pl)
        ev(t + time, "question_left", qid)

        total_time[qid] = total_time.get(qid, 0) + time
        visits[qid] = visits.get(qid, 0) + 1
        final = answers[-1] if answers else None
        truth[qid] = {
            "approach_id": f"{qid}_{suffix}" if suffix else None,
            "answer": final, "correct": correct if final is not None else None,
            "error_type": etype if final is not None else "none", "error_step": estep,
        }
        return t + time, True

    t = 1
    revisit: list[dict] = []
    for q in order:
        if t >= budget - 20:
            break
        qid = q["question_id"]
        skip = qid not in overrides and rng.random() < p["skip_prob"] * (q["difficulty"] / 3)
        if skip:
            t = brief_visit(q, t)
            revisit.append(q)
            continue
        t, _ = solve_visit(q, t)
    for q in revisit:
        if t < budget - 40 and rng.random() < p["revisit_prob"]:
            t, _ = solve_visit(q, t, first_solve_scale=0.8)

    t_end = min(budget, t + rng.randint(5, 40))
    ev(t_end, "attempt_submitted", None, {"questions_answered": sum(1 for v in truth.values() if v["answer"])})
    if gap:
        g0, g1 = min(gap[0], t_end - 2), min(gap[1], t_end - 1)
        if g1 > g0:
            ev(g0, "connection_lost")
            ev(g1, "connection_restored")

    raw.sort(key=lambda r: (r[0], r[1]))
    drift = rng.uniform(-3, 3)
    mono_base = rng.randint(1_000_000, 90_000_000)
    events = []
    for i, (t_ms, _, typ, qid, payload) in enumerate(raw, start=1):
        ts = start_epoch + dt.timedelta(seconds=t_ms / 1000 + drift)
        events.append({
            "event_id": f"ev_{attempt_id}_{i:04d}", "attempt_id": attempt_id, "seq_no": i,
            "client_ts": ts.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", "mono_ms": mono_base + t_ms,
            "type": typ, "question_id": qid, "payload": payload,
        })
    for qid, tr in truth.items():
        tr["time_s"] = total_time[qid]
        tr["visits"] = visits[qid]
    return {"events": events, "truth": truth, "total_s": t_end}
