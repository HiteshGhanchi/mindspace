"""S3: triage labels per question, and which questions go to the AI ruling (S4).

r = time / class median of correct solvers. Labels (all thresholds in config/rules.yaml):
  wrong          final answer wrong
  slow_correct   correct and r >= 1.5
  right_to_wrong first answer right, final answer wrong
  long_skip      no answer, but >= 120 s spent
A question is selected for AI only if it has a label AND an accepted, good-quality photo.
"""
from __future__ import annotations

from mindmap.common import db
from mindmap.common.settings import rules


def classify(fact: dict, median_s: float | None, has_photo: bool) -> dict:
    r = rules()["triage"]
    ratio = round(fact["time_sec"] / median_s, 2) if median_s and fact["time_sec"] else None
    bucket = None if ratio is None else ("fast" if ratio <= r["fast_ratio_max"] else
                                         "slow" if ratio >= r["slow_ratio_min"] else "normal")
    labels = []
    if fact["status"] == "wrong":
        labels.append("wrong")
    if fact["status"] == "correct" and ratio is not None and ratio >= r["slow_correct_ratio"]:
        labels.append("slow_correct")
    if fact["change_direction"] == "right_to_wrong":
        labels.append("right_to_wrong")
    if fact["status"] == "skipped" and fact["time_sec"] >= r["long_skip_sec"]:
        labels.append("long_skip")
    return {"time_ratio": ratio, "speed_bucket": bucket, "labels": labels, "has_photo": has_photo,
            "selected": bool(labels) and has_photo}


def run_bundle(test_id: str, attempt_ids: list[str]) -> int:
    with db.connect() as con:
        med = dict(con.execute("SELECT question_id, median_time_correct_s FROM class_stat WHERE test_id=%s",
                               (test_id,)).fetchall())
        photos = set(con.execute(
            "SELECT attempt_id, question_id FROM rough_work_ref WHERE attempt_id = ANY(%s) "
            "AND status='accepted' AND quality='good'", (attempt_ids,)).fetchall())
        rows = []
        for a, q, t, st, dr in con.execute(
                "SELECT attempt_id, question_id, time_sec, status, change_direction FROM question_fact "
                "WHERE attempt_id = ANY(%s)", (attempt_ids,)).fetchall():
            c = classify({"time_sec": t, "status": st, "change_direction": dr}, med.get(q), (a, q) in photos)
            rows.append((a, q, c["time_ratio"], c["speed_bucket"], c["labels"], c["has_photo"], c["selected"]))
        con.cursor().executemany(
            """INSERT INTO triage (attempt_id, question_id, time_ratio, speed_bucket, labels, has_photo, selected)
               VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (attempt_id, question_id) DO UPDATE SET
               time_ratio=EXCLUDED.time_ratio, speed_bucket=EXCLUDED.speed_bucket, labels=EXCLUDED.labels,
               has_photo=EXCLUDED.has_photo, selected=EXCLUDED.selected""", rows)
        con.commit()
    return len(rows)
