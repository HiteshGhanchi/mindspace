"""After the planned test is taken, compare plan vs actual (code), record it, and set action_followed on the profile rows.

actual = that attempt's Layer 2 summary (section minutes, navigation order) + the longest single-question time from the facts.
A plan is 'followed' only when ALL of: order matches, every section time is within 10% of its box (plus a small slack that scales
with the test length), no question ran past the per-question cap (+10%), and with an endgame review at least the review minutes
were left at the end. Each part also maps to the insight action it stands for, so the profile row for that action is updated.
"""
from __future__ import annotations

from psycopg.types.json import Jsonb

from mindmap.common.settings import rules

# plan part -> (action id, profile table, key column, row name)
PART_ROW = {
    "boxes": ("timebox", "skill_state", "skill", "time_management"),
    "cap": ("timebox", "behaviour_trait", "trait_id", "overruns_hard_questions"),
    "review": ("final_review", "behaviour_trait", "trait_id", "late_rush"),
    "order": ("start_strongest", None, None, None),
}


def check_plan(chosen: dict, summ: dict, duration_min: int = 60, max_q_min: float | None = None) -> dict:
    pct = rules()["strategy"]["adjust_pct"] / 100
    beh, secs = summ["behaviour"], summ["sections"]
    slack = duration_min / 60                                   # one minute of slack per hour of test
    review_min = chosen.get("review_min", rules()["strategy"]["review_min"] if chosen["endgame"] == "review5" else 0)
    cap = chosen["per_question_cap_min"]
    over_cap = (max_q_min > cap * (1 + pct)) if max_q_min is not None else (cap <= 5 and beh["n_over_5min"] > 0)
    d = {"order": beh["nav_sections"] == chosen["section_order"],
         "boxes": all(s in secs and secs[s]["time_min"] <= chosen["time_box_min"][s] * (1 + pct) + slack for s in chosen["time_box_min"]),
         "cap": not over_cap,
         "review": True if review_min == 0 else beh["unused_min"] >= review_min}
    return {"followed": all(d.values()), "parts": d}


def apply_to_profile(con, sid: str, parts: dict, seq: int) -> list[dict]:
    """Set action_followed on the profile rows whose pending action this plan covered. Returns what was set."""
    done = []
    for part, ok in parts.items():
        action, table, key, name = PART_ROW[part]
        if not table:
            continue
        row = con.execute(f"SELECT last_action FROM {table} WHERE student_id=%s AND {key}=%s AND last_action LIKE %s AND action_followed IS NULL "
                          f"AND last_action_seq < %s",          # only actions given after an EARLIER test, never this test's own
                          (sid, name, action + ":%", seq)).fetchone()
        if row:
            con.execute(f"UPDATE {table} SET action_followed=%s WHERE student_id=%s AND {key}=%s", (ok, sid, name))
            done.append({"row": name, "action": row[0], "followed": ok, "from_plan_part": part})
    return done


def record(con, sid: str, test_id: str) -> dict | None:
    """Run after the test's analysis. Writes followed + followed_detail (and profile action_followed); None if not ready."""
    row = con.execute("SELECT chosen FROM strategy_plan WHERE student_id=%s AND test_id=%s", (sid, test_id)).fetchone()
    s = con.execute("SELECT s.totals, s.sections, s.behaviour FROM test_summary s JOIN attempt a USING (attempt_id) "
                    "WHERE a.student_id=%s AND a.test_id=%s", (sid, test_id)).fetchone()
    if not row or not s:
        return None
    dur = con.execute("SELECT duration_min FROM test WHERE test_id=%s", (test_id,)).fetchone()[0]
    mq = con.execute("SELECT max(f.time_sec)/60.0 FROM question_fact f JOIN attempt a USING (attempt_id) WHERE a.student_id=%s AND a.test_id=%s",
                     (sid, test_id)).fetchone()[0]
    verdict = check_plan(row[0], {"totals": s[0], "sections": s[1], "behaviour": s[2]}, dur, float(mq) if mq is not None else None)
    seq = con.execute("SELECT seq FROM test WHERE test_id=%s", (test_id,)).fetchone()[0]
    verdict["profile_rows"] = apply_to_profile(con, sid, verdict["parts"], seq)
    verdict["max_question_min"] = round(float(mq), 1) if mq is not None else None
    con.execute("UPDATE strategy_plan SET followed=%s, followed_detail=%s WHERE student_id=%s AND test_id=%s",
                (verdict["followed"], Jsonb(verdict), sid, test_id))
    return verdict
