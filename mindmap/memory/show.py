"""M8 example: att_8812 section table, time sinks, the insight prompt, the insight JSON, the checks."""
from __future__ import annotations

import json
import sys

from mindmap.common import db
from mindmap.common.settings import rules


def main(attempt: str = "att_8812") -> None:
    with db.connect() as con:
        tot, sec, diag, sinks, beh = con.execute(
            "SELECT totals, sections, diagnoses, time_sinks, behaviour FROM test_summary WHERE attempt_id=%s",
            (attempt,)).fetchone()
        print(f"== Layer 2 summary for {attempt} (code only) ==\n")
        print(f"totals: marks {tot['marks']}/{tot['max_marks']}, attempted {tot['attempted']}/{tot['questions']}, "
              f"correct {tot['correct']}, wrong {tot['wrong']}, saveable {tot['saveable_min']} min\n")
        print(f"{'section':<10} {'correct':>8} {'acc':>5} {'class':>6} {'time':>7} {'typical':>8} {'over':>6}")
        for name, s in sec.items():
            print(f"{name:<10} {s['correct']:>3}/{s['attempted']:<4} {s['accuracy_pct']:>4}% {s['class_acc_pct']:>5}% "
                  f"{s['time_min']:>6}m {s['typical_min']:>7}m {s['over_min']:>5}m")
        ts = rules()["time_sinks"]
        print(f"\ntime sinks stored: {len(sinks)} (rule: excess >= {ts['excess_min_abs_min']} min, or >= {ts['excess_ratio']}x "
              f"median with excess >= {ts['excess_ratio_min_excess_min']} min; at least {ts['store_min']} stored, at most {ts['send_max']} sent)")
        print(f"{'q':<4} {'concept':<22} {'time':>6} {'median':>7} {'excess':>7} {'qualifies':<9} diagnosis")
        for s in sinks:
            print(f"{s['q']:<4} {s['concept']:<22} {s['time_s'] / 60:>5.1f}m {s['median_s'] / 60:>6.1f}m {s['excess_s'] / 60:>6.1f}m "
                  f"{str(s['qualifies']):<9} {s['diagnosis']}  (saveable {s['cost_min']})")
        print(f"\ndiagnosis counts: {diag}")
        print(f"behaviour facts: {json.dumps(beh)}")

        h, f, a, ver, prompt, ptok, checks, src = con.execute(
            "SELECT headline, findings, actions, verified, prompt_text, prompt_tokens, checks, source "
            "FROM test_insight WHERE attempt_id=%s", (attempt,)).fetchone()
        print(f"\n== AI CALL #2 (insight) prompt for {attempt}: {ptok} tokens (budget {rules()['tokens']['prompt_budget']}) ==\n")
        print(prompt)
        print("\n== insight returned (source: %s) ==" % src)
        print(json.dumps({"headline": h, "findings": f, "actions": a}, indent=1))
        ok = sum(c["ok"] for c in checks)
        print(f"\n== code verification: {ok}/{len(checks)} checks passed, verified={ver} ==")
        for c in checks:
            print(f"  [{'x' if c['ok'] else ' '}] {c['check']} {('- ' + c['detail']) if c['detail'] else ''}")

        print("\n== the other paths ==")
        r = con.execute("SELECT headline, source FROM test_insight WHERE attempt_id='att_8813'").fetchone()
        print(f"att_8813 (Haiku quoted '12.7 minutes', not in the prompt -> failed check -> Sonnet): source={r[1]}")
        p = con.execute("SELECT prompt_text FROM test_insight WHERE attempt_id='att_8813'").fetchone()[0]
        print("att_8813 prompt carries the last headline only (1 line of history):",
              [l for l in p.splitlines() if l.startswith("PREVIOUS")][0])


if __name__ == "__main__":
    main(*sys.argv[1:2])
