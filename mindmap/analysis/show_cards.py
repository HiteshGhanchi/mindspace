"""M7 example: S5 approach timing for Q14, the att_8812 Q14 card, guardrail cases, diagnosis counts."""
from __future__ import annotations

import json

from mindmap.common import db


def main() -> None:
    with db.connect() as con:
        print("S5  approach_timing, GT1 Q14 (correct solvers in the background class, lower median):")
        for a, lab, n, m in con.execute(
                "SELECT t.approach_id, ap.label, t.n_correct, t.median_time_s FROM approach_timing t "
                "JOIN approach ap ON ap.test_id=t.test_id AND ap.approach_id=t.approach_id "
                "WHERE t.test_id='GT1' AND t.question_id='Q14' ORDER BY t.median_time_s"):
            print(f"    {a:<10} {lab:<16} n={n:<3} median={m}s ({m / 60:.1f} min)")
        print("    (approaches with fewer than 10 correct solvers get no row)")

        card, diag, sv = con.execute("SELECT card, diagnosis, minutes_saveable FROM question_card "
                                     "WHERE attempt_id='att_8812' AND question_id='Q14'").fetchone()
        print(f"\nS6  question card att_8812 Q14   diagnosis={diag}  minutes_saveable={sv}")
        print(json.dumps(card, indent=1))
        print(f"\n    student sees:  \"{card['line']}\"")
        print(f"    the arithmetic (code, not AI): {card['time_s']}s - {card['approach']['specified_median_s']}s"
              f" = {card['time_s'] - card['approach']['specified_median_s']}s = {sv} min")

        print("\nS6  guardrails: rulings that were ignored (ai_used=false although a ruling exists):")
        for a, q, ign, line in con.execute(
                "SELECT c.attempt_id, c.question_id, c.card->>'ignored_ai', c.card->>'line' FROM question_card c "
                "WHERE c.card->>'ignored_ai' IS NOT NULL ORDER BY 1,2"):
            print(f"    {a} {q}: ignored because {ign}   -> falls back to: \"{line}\"")

        print("\nS6  att_8812 cards that are not 'ok' (this is what feeds the Layer 2 summary in M8):")
        for d, line, sv in con.execute(
                "SELECT diagnosis, card->>'line', minutes_saveable FROM question_card WHERE attempt_id='att_8812' "
                "AND diagnosis<>'ok' ORDER BY minutes_saveable DESC, question_id LIMIT 12"):
            print(f"    {d:<22} {line}")
        print("\nS6  diagnosis counts per persona attempt:")
        for a, s, t, c in con.execute(
                """SELECT c.attempt_id, a.student_id, a.test_id, string_agg(d || '=' || n, ' ' ORDER BY n DESC) FROM (
                     SELECT attempt_id, diagnosis d, count(*) n FROM question_card GROUP BY 1,2) c
                   JOIN attempt a USING (attempt_id) JOIN student st USING (student_id) WHERE NOT st.is_background
                   GROUP BY 1,2,3 ORDER BY 2,1 LIMIT 5"""):
            print(f"    {a} {s} {t}: {c}")
        print("    ...")


if __name__ == "__main__":
    main()
