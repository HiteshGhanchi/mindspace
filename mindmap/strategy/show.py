"""M10 example: candidates, the exact prompt with its token count, the chosen plan, validation, plan-vs-actual."""
from __future__ import annotations

import json
import sys

from mindmap.common import db
from mindmap.common.settings import rules
from mindmap.strategy import follow
from mindmap.strategy.run import P


def main(sid: str = "s_1042", test: str = "GT4") -> None:
    with db.connect() as con:
        cands, chosen, why, prompt, ptok, val, src, mv = con.execute(
            "SELECT candidates, chosen, why, prompt_text, prompt_tokens, validation, source, model_view FROM strategy_plan "
            "WHERE student_id=%s AND test_id=%s", (sid, test)).fetchone()
        print(f"== Pre-exam strategy for {sid} / {test} ==\n")
        print("planner (code): 6 section orders x 3 time-box options x 2 caps x 2 endgame rules = 72 plans scored; top 3 kept")
        print("expected-marks inputs (from the profile):")
        for s, d in mv["sections"].items():
            print(f"   {s:<10} accuracy {d['acc']:.2f}  pace {d['speed']:.2f}x class  class-typical {d['typical_min']:.1f} min")
        print("   traits:", {k: round(v, 2) for k, v in mv["traits"].items() if v >= 0.5})
        print("\ncandidates:")
        for c in cands:
            print("  ", P.plan_line(c))
            print("      per-section expected:", {s: p["marks"] for s, p in c["parts"].items()})
        print(f"\n== AI CALL #3 prompt ({ptok} tokens, budget {rules()['tokens']['prompt_budget']}) ==\n")
        print(prompt)
        print(f"\n== plan returned (source: {src}) ==")
        print(json.dumps(chosen, indent=1))
        ok = sum(c["ok"] for c in val)
        print(f"\n== code validation: {ok}/{len(val)} checks passed ==")
        for c in val:
            print(f"  [{'x' if c['ok'] else ' '}] {c['check']}" + (f" - {c['detail']}" if c["detail"] else ""))
        for s2, src2 in con.execute("SELECT student_id, source FROM strategy_plan WHERE student_id<>%s ORDER BY 1", (sid,)):
            print(f"\n{s2}: plan source = {src2}" + ("  (Haiku's plan failed validation, Sonnet's passed)" if src2 == "sonnet" else ""))

        print("\n== plan vs actual (runs after the test is taken; GT4 has not happened, so this is a DRY RUN) ==")
        print("If the student repeated their GT3 behaviour, the plan would be judged:")
        s = con.execute("SELECT s.totals, s.sections, s.behaviour FROM test_summary s JOIN attempt a USING (attempt_id) "
                        "WHERE a.student_id=%s AND a.test_id='GT3'", (sid,)).fetchone()
        v = follow.check_plan(chosen, {"totals": s[0], "sections": s[1], "behaviour": s[2]})
        print(f"   followed={v['followed']}  parts={v['parts']}")
        print(f"   (GT3 order was {s[2]['nav_sections']}, planned {chosen['section_order']}; Maths took {s[1]['Maths']['time_min']} min vs box {chosen['time_box_min']['Maths']})")


if __name__ == "__main__":
    main(*sys.argv[1:3])
