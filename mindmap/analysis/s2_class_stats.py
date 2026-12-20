"""S2: class statistics per question. Runs after ALL S1 bundles are done (a barrier).

Cohort = the background class (is_background students). The three personas are excluded so that a
student can never move the baseline they are compared against.
Median is the LOWER median of correct solvers' time, so it is always an observed whole second.
"""
from __future__ import annotations

import statistics
from collections import defaultdict

from mindmap.common import db


def run(test_id: str) -> int:
    with db.connect() as con:
        by = defaultdict(list)
        for q, status, t in con.execute(
                """SELECT f.question_id, f.status, f.time_sec FROM question_fact f
                   JOIN attempt a USING (attempt_id) JOIN student s USING (student_id)
                   WHERE a.test_id=%s AND s.is_background""", (test_id,)):
            by[q].append((status, t))
        rows = []
        for q, items in by.items():
            correct = [t for st, t in items if st == "correct"]
            rows.append((test_id, q, len(items), round(100 * len(correct) / len(items), 1),
                         statistics.median_low(correct) if correct else None))
        con.cursor().executemany(
            """INSERT INTO class_stat (test_id, question_id, n_attempts, pct_correct, median_time_correct_s)
               VALUES (%s,%s,%s,%s,%s) ON CONFLICT (test_id, question_id) DO UPDATE SET
               n_attempts=EXCLUDED.n_attempts, pct_correct=EXCLUDED.pct_correct,
               median_time_correct_s=EXCLUDED.median_time_correct_s""", rows)
        con.commit()
    return len(rows)
