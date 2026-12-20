"""Token ledger report: calls, tokens and cost per prompt type, per test, cache hits, and the token budget
(average tokens per AI call, cost of one 5,000-student test in batch and live mode)."""
from __future__ import annotations

from mindmap.ai.ledger import cost_usd
from mindmap.common import db
from mindmap.common.settings import rules

STUDENTS = 5000


def budget(con) -> dict:
    """Average tokens per call from the ledger (non-cache Haiku calls) x calls per student per test."""
    avg = {}
    for ptype, n, i, o in con.execute(
            "SELECT prompt_type, count(*), avg(input_tokens), avg(output_tokens) FROM token_ledger "
            "WHERE NOT cache_hit AND NOT is_retry GROUP BY 1"):
        avg[ptype] = {"calls": n, "in": float(i), "out": float(o)}
    sonnet = {p: int(n) for p, n in con.execute("SELECT prompt_type, count(*) FROM token_ledger WHERE is_retry GROUP BY 1")}
    n_att = con.execute("SELECT count(*) FROM attempt a JOIN student s USING (student_id) JOIN test t USING (test_id) "
                        "WHERE NOT s.is_background AND t.status='taken'").fetchone()[0]
    per_student = {"ruling": avg["ruling"]["calls"] / n_att, "insight": 1.0, "strategy": 1.0}
    rows, totals = [], {"live": 0.0, "batch": 0.0}
    for p in ("ruling", "insight", "strategy"):
        a = avg[p]
        retry_rate = sonnet.get(p, 0) / a["calls"]
        row = {"type": p, "avg_in": round(a["in"]), "avg_out": round(a["out"]), "calls_per_student": round(per_student[p], 2),
               "sonnet_retry_rate": round(retry_rate, 3)}
        for mode in ("live", "batch"):
            main = cost_usd("claude-haiku-5-5", mode, a["in"], a["out"])
            retry = cost_usd("claude-sonnet-5-5", mode, a["in"], a["out"]) * retry_rate
            row[f"usd_per_student_{mode}"] = (main + retry) * per_student[p]
            totals[mode] += row[f"usd_per_student_{mode}"]
        rows.append(row)
    return {"rows": rows, "students": STUDENTS, "persona_attempts": n_att,
            "usd_5k_live": round(totals["live"] * STUDENTS, 2), "usd_5k_batch": round(totals["batch"] * STUDENTS, 2),
            "tokens_per_student": round(sum(r["calls_per_student"] * (r["avg_in"] + r["avg_out"]) for r in rows))}


def print_report() -> dict:
    with db.connect() as con:
        print("== token ledger: every AI call, by prompt type ==")
        print(f"{'type':<9} {'model':<18} {'mode':<9} {'calls':>5} {'cache hits':>10} {'input tok':>10} {'output tok':>10} {'cost USD':>9}")
        for t, m, mode, calls, hits, i, o, c in con.execute(
                "SELECT prompt_type, model, ai_mode, count(*) FILTER (WHERE NOT cache_hit), count(*) FILTER (WHERE cache_hit), "
                "sum(input_tokens), sum(output_tokens), sum(cost_usd) FROM token_ledger GROUP BY 1,2,3 ORDER BY 1,2"):
            print(f"{t:<9} {m:<18} {mode:<9} {calls:>5} {hits:>10} {i:>10} {o:>10} {float(c):>9.4f}")
        print("\n== cost per test (all AI calls) ==")
        print(f"{'test':<6} {'calls':>5} {'input tok':>10} {'output tok':>10} {'cost USD':>9}")
        for t, calls, i, o, c in con.execute(
                "SELECT test_id, count(*) FILTER (WHERE NOT cache_hit), sum(input_tokens), sum(output_tokens), sum(cost_usd) "
                "FROM token_ledger GROUP BY 1 ORDER BY 1"):
            print(f"{t:<6} {calls:>5} {i:>10} {o:>10} {float(c):>9.4f}")
        b = budget(con)
        print("\n== token budget per AI call (ledger averages; recorded mode uses estimated token counts) ==")
        print(f"{'call':<9} {'avg input':>9} {'avg output':>10} {'calls/student':>13} {'Sonnet retries':>14} {'$/student live':>15} {'$/student batch':>16}")
        for r in b["rows"]:
            print(f"{r['type']:<9} {r['avg_in']:>9} {r['avg_out']:>10} {r['calls_per_student']:>13} {r['sonnet_retry_rate']:>13.1%} "
                  f"{r['usd_per_student_live']:>15.5f} {r['usd_per_student_batch']:>16.5f}")
        print(f"\nOne {b['students']:,}-student test: ~{b['tokens_per_student'] * b['students'] / 1e6:.0f}M tokens, "
              f"${b['usd_5k_batch']:,} in batch mode (Case A) or ${b['usd_5k_live']:,} live (Case B).")
        print(f"(rulings/student = {b['rows'][0]['calls_per_student']}, taken from the {b['persona_attempts']} persona attempts: "
              "an assumption, real cohorts have fewer wrong answers with photos)")
        return b


if __name__ == "__main__":
    print_report()
