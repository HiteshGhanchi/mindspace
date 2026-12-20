"""After the planned test is taken, compare plan vs actual (code) and set strategy_plan.followed.

actual comes from that attempt's Layer 2 summary: sections (time_min), behaviour (nav_sections, n_over_5min,
unused_min). A plan is 'followed' when the order matches, every section time is within 10% (plus a minute)
of its box, no question overran the cap (proxy: nothing over 5 min when the cap is <= 5), and, with an
endgame review, at least the review minutes were left unspent at the end."""
from __future__ import annotations

from psycopg.types.json import Jsonb

from mindmap.common.settings import rules


def check_plan(chosen: dict, summ: dict) -> dict:
    pct = rules()["strategy"]["adjust_pct"] / 100
    beh, secs = summ["behaviour"], summ["sections"]
    d = {"order": beh["nav_sections"] == chosen["section_order"]}
    d["boxes"] = all(s in secs and secs[s]["time_min"] <= chosen["time_box_min"][s] * (1 + pct) + 1.0
                     for s in chosen["time_box_min"])
    d["cap"] = not (chosen["per_question_cap_min"] <= 5 and beh["n_over_5min"] > 0)
    d["review"] = True if chosen["endgame"] == "none" else beh["unused_min"] >= rules()["strategy"]["review_min"]
    return {"followed": all(d.values()), "parts": d}


def record(con, sid: str, test_id: str) -> dict | None:
    """Run after the test's analysis. Writes followed + followed_detail; returns the verdict (None if not ready)."""
    row = con.execute("SELECT chosen FROM strategy_plan WHERE student_id=%s AND test_id=%s", (sid, test_id)).fetchone()
    s = con.execute("SELECT s.totals, s.sections, s.behaviour FROM test_summary s JOIN attempt a USING (attempt_id) "
                    "WHERE a.student_id=%s AND a.test_id=%s", (sid, test_id)).fetchone()
    if not row or not s:
        return None
    verdict = check_plan(row[0], {"totals": s[0], "sections": s[1], "behaviour": s[2]})
    con.execute("UPDATE strategy_plan SET followed=%s, followed_detail=%s WHERE student_id=%s AND test_id=%s",
                (verdict["followed"], Jsonb(verdict["parts"]), sid, test_id))
    return verdict
