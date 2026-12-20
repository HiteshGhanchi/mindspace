"""S5: median time per approach per question, from correct solvers only. Barrier: needs all S4 rulings.

An approach needs >= approach_timing.min_correct_solvers correct solvers to get a median, otherwise it
is left out (a median of 3 people is noise). Cohort = background class, via class_approach.
"""
from __future__ import annotations

import statistics
from collections import defaultdict

from mindmap.common import db
from mindmap.common.settings import rules


def medians(rows: list[tuple[str, str, int]], min_n: int) -> list[tuple[str, str, int, int]]:
    """rows: (question_id, approach_id, time_sec) of correct solvers -> (q, approach, n, lower median)."""
    by = defaultdict(list)
    for q, a, t in rows:
        by[(q, a)].append(t)
    return [(q, a, len(ts), statistics.median_low(ts)) for (q, a), ts in sorted(by.items()) if len(ts) >= min_n]


def run(test_id: str) -> int:
    with db.connect() as con:
        rows = con.execute(
            """SELECT ca.question_id, ca.approach_id, f.time_sec FROM class_approach ca
               JOIN attempt a USING (attempt_id) JOIN student s USING (student_id)
               JOIN question_fact f ON f.attempt_id=ca.attempt_id AND f.question_id=ca.question_id
               WHERE a.test_id=%s AND s.is_background AND f.status='correct'""", (test_id,)).fetchall()
        out = medians(rows, rules()["approach_timing"]["min_correct_solvers"])
        con.execute("DELETE FROM approach_timing WHERE test_id=%s", (test_id,))
        con.cursor().executemany(
            "INSERT INTO approach_timing (test_id, question_id, approach_id, n_correct, median_time_s) "
            "VALUES (%s,%s,%s,%s,%s)", [(test_id, q, a, n, m) for q, a, n, m in out])
        con.commit()
    return len(out)
