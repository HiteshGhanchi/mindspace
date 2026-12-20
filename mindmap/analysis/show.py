"""Print the M5 example: one attempt's Q14 fact, the class stat, the triage labels."""
from __future__ import annotations

import sys

from mindmap.common import db


def main(attempt: str = "att_8812", qid: str = "Q14") -> None:
    with db.connect() as con:
        test = con.execute("SELECT test_id FROM attempt WHERE attempt_id=%s", (attempt,)).fetchone()[0]
        cols = "question_id, time_sec, visits, visit_order, final_answer, status, marked_review, answer_changes, change_direction"
        print(f"S1  question_fact for {attempt} {qid}:")
        print("   ", dict(zip(cols.split(", "), con.execute(f"SELECT {cols} FROM question_fact WHERE attempt_id=%s AND question_id=%s", (attempt, qid)).fetchone())))
        print(f"\nS2  class_stat for {test} {qid} (background class only, median = lower median of correct solvers):")
        n, pct, med = con.execute("SELECT n_attempts, pct_correct, median_time_correct_s FROM class_stat "
                                  "WHERE test_id=%s AND question_id=%s", (test, qid)).fetchone()
        print(f"    n_attempts={n}  pct_correct={pct}%  median_time_correct={med}s")
        print(f"\nS3  triage for {attempt} {qid}:")
        t = con.execute("SELECT time_ratio, speed_bucket, labels, has_photo, selected FROM triage "
                        "WHERE attempt_id=%s AND question_id=%s", (attempt, qid)).fetchone()
        print("   ", dict(zip(["time_ratio", "speed_bucket", "labels", "has_photo", "selected"], t)))
        print(f"\nS3  all questions selected for the AI ruling in {attempt} (label + photo):")
        for q, r, b, lab in con.execute("SELECT question_id, time_ratio, speed_bucket, labels FROM triage "
                                        "WHERE attempt_id=%s AND selected ORDER BY length(question_id), question_id", (attempt,)):
            print(f"    {q:<4} r={r!s:<5} {b or '-':<7} {','.join(lab)}")
        print("\nS3  selection summary for the 12 persona attempts (selected / labelled / labelled-without-photo):")
        for r in con.execute("""SELECT a.attempt_id, s.student_id, a.test_id,
                 count(*) FILTER (WHERE t.selected), count(*) FILTER (WHERE cardinality(t.labels)>0),
                 count(*) FILTER (WHERE cardinality(t.labels)>0 AND NOT t.has_photo)
               FROM triage t JOIN attempt a USING (attempt_id) JOIN student s USING (student_id)
               WHERE NOT s.is_background GROUP BY 1,2,3 ORDER BY 2, a.attempt_id"""):
            print("   ", r)
        print("\nS3  label counts, class vs all personas, GT1:")
        for r in con.execute("""SELECT unnest(labels) l, count(*) FROM triage t JOIN attempt a USING (attempt_id)
                                WHERE a.test_id='GT1' GROUP BY 1 ORDER BY 2 DESC"""):
            print("   ", r)


if __name__ == "__main__":
    main(*sys.argv[1:3])
