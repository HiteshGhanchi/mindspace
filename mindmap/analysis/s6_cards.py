"""S6: the question card (Layer 1). Diagnosis, guardrails and minutes_saveable are CODE, never AI.

The AI ruling is only an input. It is ignored (ai_used=false, with the reason on the card) when
  - confidence < ai.ruling_min_confidence                        (not sure)
  - error_type is off_topic / unreadable                          (nothing usable)
  - it contradicts the logged facts (correct answer but an error reported, or a wrong answer with
    "no error" unless the answer was changed right -> wrong)
Diagnoses: ok, inefficient_method, time_sink, sign_error, calculation_error, concept_error,
careless_guess, changed_right_to_wrong, unclassified_wrong, skipped.
"""
from __future__ import annotations

from collections import defaultdict

from psycopg.types.json import Jsonb

from mindmap.common import db
from mindmap.common.settings import rules

ERR_TO_DIAG = {"sign_error": "sign_error", "calculation": "calculation_error", "concept": "concept_error",
               "incomplete": "careless_guess"}


def trust(ruling: dict | None, fact: dict) -> tuple[bool, str | None]:
    if ruling is None:
        return False, None
    if ruling["confidence"] < rules()["ai"]["ruling_min_confidence"]:
        return False, "low_confidence"
    et = ruling["error_type"]
    if et in ("off_topic", "unreadable"):
        return False, et
    if fact["status"] == "correct" and et != "none":
        return False, "contradicts_facts: answer is correct but an error was reported"
    if fact["status"] == "wrong" and et == "none" and fact["change_direction"] != "right_to_wrong":
        return False, "contradicts_facts: answer is wrong but no error was reported"
    return True, None


def decide(q: dict, fact: dict, tri: dict, class_median: int | None, ruling: dict | None,
           timing: dict[str, int], labels: dict[str, str], specified_id: str) -> dict:
    """Pure function. timing: approach_id -> median seconds (>= min solvers). labels: approach_id -> label."""
    ok, ignored = trust(ruling, fact)
    ai = ruling if ok else None
    used = ai["approach_id"] if ai else None
    t, status = fact["time_sec"], fact["status"]
    a1, used_med = timing.get(specified_id), timing.get(used) if used else None
    excess = max(0, t - class_median) / 60 if class_median else 0.0
    diag, saveable = "ok", 0.0
    if fact["change_direction"] == "right_to_wrong":
        diag = "changed_right_to_wrong"
    elif status == "wrong":
        diag = ERR_TO_DIAG[ai["error_type"]] if ai else (
            "careless_guess" if tri["speed_bucket"] == "fast" else "unclassified_wrong")
    elif status == "skipped":
        diag, saveable = ("time_sink", excess) if "long_skip" in tri["labels"] else ("skipped", 0.0)
    elif (ai and used != specified_id and a1 and used_med and used_med > a1 and t - a1 >= rules()["cards"]["min_saveable_sec"]):
        diag, saveable = "inefficient_method", (t - a1) / 60
    elif "slow_correct" in tri["labels"]:
        diag, saveable = "time_sink", excess
    saveable = round(saveable, 1)

    qid = q["question_id"]
    step = f" at step {ai['error_step']}" if ai and ai.get("error_step") else ""
    line = {
        "inefficient_method": f"{qid}: {labels.get(used)} instead of {labels.get(specified_id)}, {saveable} min saveable",
        "time_sink": f"{qid}: {t // 60} min {t % 60:02d}s, {saveable} min over the class median",
        "sign_error": f"{qid}: sign error{step} ({q['concept'].replace('_', ' ')})",
        "calculation_error": f"{qid}: calculation slip{step} ({q['concept'].replace('_', ' ')})",
        "concept_error": f"{qid}: concept gap{step} in {q['concept'].replace('_', ' ')}",
        "careless_guess": f"{qid}: answered in {t}s with little work, wrong",
        "changed_right_to_wrong": f"{qid}: first answer was right, changed to wrong",
        "unclassified_wrong": f"{qid}: wrong ({q['concept'].replace('_', ' ')})",
        "skipped": f"{qid}: not attempted", "ok": f"{qid}: fine",
    }[diag]
    card = {"q": qid, "section": q["section"], "concept": q["concept"], "status": status, "time_s": t,
            "class_median_s": class_median, "ratio": tri["time_ratio"], "labels": tri["labels"],
            "approach": ({"used": used, "used_label": labels.get(used), "specified_label": labels.get(specified_id),
                          "used_median_s": used_med, "specified_median_s": a1} if ai else None),
            "ai": ({"error_type": ai["error_type"], "error_step": ai["error_step"], "confidence": ai["confidence"],
                    "failed_checks": [k for k, v in ai["checks"].items() if not v]} if ai else None),
            "ignored_ai": ignored, "saveable_min": saveable, "line": line}
    return {"diagnosis": diag, "approach_id": used, "minutes_saveable": saveable, "ai_used": ai is not None, "card": card}


def run_bundle(test_id: str, attempt_ids: list[str]) -> int:
    with db.connect() as con:
        qs = {r[0]: dict(zip(["question_id", "section", "concept"], r)) for r in con.execute(
            "SELECT question_id, section, concept FROM question WHERE test_id=%s", (test_id,))}
        med = dict(con.execute("SELECT question_id, median_time_correct_s FROM class_stat WHERE test_id=%s", (test_id,)))
        timing, labels, spec = defaultdict(dict), {}, {}
        for q, a, m in con.execute("SELECT question_id, approach_id, median_time_s FROM approach_timing WHERE test_id=%s",
                                   (test_id,)):
            timing[q][a] = m
        for q, a, lab, is_spec in con.execute("SELECT question_id, approach_id, label, is_specified FROM approach "
                                              "WHERE test_id=%s", (test_id,)):
            labels[a] = lab
            if is_spec:
                spec[q] = a
        rulings = {(a, q): {"approach_id": ap, "error_type": et, "error_step": es, "checks": ch, "confidence": cf}
                   for a, q, ap, et, es, ch, cf in con.execute(
                       "SELECT attempt_id, question_id, approach_id, error_type, error_step, checks, confidence "
                       "FROM ai_ruling WHERE attempt_id = ANY(%s)", (attempt_ids,))}
        tri = {(a, q): {"time_ratio": r, "speed_bucket": b, "labels": l} for a, q, r, b, l in con.execute(
            "SELECT attempt_id, question_id, time_ratio, speed_bucket, labels FROM triage WHERE attempt_id = ANY(%s)",
            (attempt_ids,))}
        rows = []
        for a, q, t, st, dr in con.execute("SELECT attempt_id, question_id, time_sec, status, change_direction "
                                           "FROM question_fact WHERE attempt_id = ANY(%s)", (attempt_ids,)).fetchall():
            d = decide(qs[q], {"time_sec": t, "status": st, "change_direction": dr}, tri[(a, q)], med.get(q),
                       rulings.get((a, q)), timing[q], labels, spec[q])
            rows.append((a, q, d["diagnosis"], d["approach_id"], d["minutes_saveable"], d["ai_used"], Jsonb(d["card"])))
        con.cursor().executemany(
            """INSERT INTO question_card (attempt_id, question_id, diagnosis, approach_id, minutes_saveable, ai_used, card)
               VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (attempt_id, question_id) DO UPDATE SET
               diagnosis=EXCLUDED.diagnosis, approach_id=EXCLUDED.approach_id,
               minutes_saveable=EXCLUDED.minutes_saveable, ai_used=EXCLUDED.ai_used, card=EXCLUDED.card""", rows)
        con.commit()
    return len(rows)
