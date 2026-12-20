"""S1: per-question facts for each attempt, from the raw events plus the answer key. Code only, no AI.

One call of run_bundle() processes a bundle of attempts. Production: one Argo Indexed Job pod per bundle of 100.
Time on a question = sum of (question_left - question_entered) over all visits, on the device monotonic
clock. It includes time the app spent in the background (a production build would subtract it).
"""
from __future__ import annotations

from collections import defaultdict

from mindmap.common import db


def compute_facts(events: list[dict], keys: dict[str, str]) -> list[dict]:
    """events: ordered by seq_no, with type/question_id/payload/mono_ms. keys: question_id -> answer key."""
    st = {q: {"ms": 0, "visits": 0, "cur": None, "first": None, "changes": 0, "marked": False} for q in keys}
    nav: list[str] = []
    open_q, open_t = None, 0

    def close(t):
        nonlocal open_q
        if open_q is not None:
            st[open_q]["ms"] += t - open_t
            open_q = None

    for e in events:
        typ, q, t = e["type"], e["question_id"], e["mono_ms"]
        if typ == "question_entered" and q in st:
            close(t)
            open_q, open_t = q, t
            st[q]["visits"] += 1
            if q not in nav:
                nav.append(q)
        elif typ == "question_left":
            if open_q == q:
                close(t)
        elif typ == "answer_set" and q in st:
            pl = e["payload"]
            ans, s = str(pl["answer"] if "answer" in pl else pl["value"]), st[q]
            if s["first"] is None:
                s["first"] = ans
            if s["cur"] is not None and ans != s["cur"]:
                s["changes"] += 1
            s["cur"] = ans
        elif typ == "answer_cleared" and q in st:
            st[q]["cur"] = None
        elif typ == "marked_for_review" and q in st:
            st[q]["marked"] = True
        elif typ == "unmarked" and q in st:
            st[q]["marked"] = False
        elif typ == "attempt_submitted":
            close(t)

    out = []
    for q, key in keys.items():
        s = st[q]
        final = s["cur"]
        status = "skipped" if final is None else ("correct" if final == key else "wrong")
        direction = "none"
        if s["changes"] and final is not None:
            first_ok, last_ok = s["first"] == key, final == key
            direction = ("right_to_wrong" if first_ok and not last_ok else
                         "wrong_to_right" if last_ok and not first_ok else
                         "wrong_to_wrong" if not first_ok and not last_ok else "none")
        out.append({"question_id": q, "time_sec": (s["ms"] + 500) // 1000, "visits": s["visits"],
                    "visit_order": nav.index(q) + 1 if q in nav else None, "final_answer": final,
                    "status": status, "marked_review": s["marked"], "answer_changes": s["changes"],
                    "change_direction": direction})
    return out


UPSERT = """INSERT INTO question_fact (attempt_id, question_id, time_sec, visits, visit_order, final_answer, status,
                marked_review, answer_changes, change_direction)
            VALUES (%(attempt_id)s,%(question_id)s,%(time_sec)s,%(visits)s,%(visit_order)s,%(final_answer)s,%(status)s,
                    %(marked_review)s,%(answer_changes)s,%(change_direction)s)
            ON CONFLICT (attempt_id, question_id) DO UPDATE SET time_sec=EXCLUDED.time_sec, visits=EXCLUDED.visits,
                visit_order=EXCLUDED.visit_order, final_answer=EXCLUDED.final_answer, status=EXCLUDED.status,
                marked_review=EXCLUDED.marked_review, answer_changes=EXCLUDED.answer_changes,
                change_direction=EXCLUDED.change_direction"""


def run_bundle(test_id: str, attempt_ids: list[str]) -> int:
    with db.connect() as con:
        keys = dict(con.execute("SELECT question_id, answer_key FROM question WHERE test_id=%s ORDER BY question_id",
                                (test_id,)).fetchall())
        by = defaultdict(list)
        for a, typ, q, payload, mono in con.execute(
                "SELECT attempt_id, type, question_id, payload, mono_ms FROM attempt_event "
                "WHERE attempt_id = ANY(%s) ORDER BY attempt_id, seq_no", (attempt_ids,)):
            by[a].append({"type": typ, "question_id": q, "payload": payload, "mono_ms": mono})
        rows = [{"attempt_id": a, **f} for a in attempt_ids for f in compute_facts(by[a], keys)]
        con.cursor().executemany(UPSERT, rows)
        con.commit()
    return len(rows)
