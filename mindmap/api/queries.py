"""Read-only queries behind the four pages (and the /api JSON). Every function only SELECTs."""
from __future__ import annotations

import json
from pathlib import Path

from mindmap.ai.prompts.insight import ACTION_HELP
from mindmap.ai.prompts.strategy import RULE_HELP
from mindmap.common import db
from mindmap.common.settings import ROOT, rules

DIAG_LABEL = {"inefficient_method": "inefficient method", "time_sink": "time sink", "sign_error": "sign error",
              "calculation_error": "calculation slip", "concept_error": "concept gap", "careless_guess": "careless guess",
              "changed_right_to_wrong": "right answer changed to wrong", "unclassified_wrong": "wrong (no rough work to judge)",
              "skipped": "not attempted", "ok": "fine"}
MISTAKES = ["sign_error", "concept_error", "calculation_error", "careless_guess", "changed_right_to_wrong", "unclassified_wrong"]
STATUS_ORDER = {"recurring": 0, "open": 1, "improving": 2, "resolved": 3, "new": 4}


def index() -> dict:
    with db.connect() as con:
        rows = con.execute(
            """SELECT s.student_id, s.name, s.persona, a.attempt_id, a.test_id, t.name, t.seq, t.status
               FROM student s JOIN attempt a USING (student_id) JOIN test t USING (test_id)
               WHERE NOT s.is_background AND s.persona<>'new student' AND t.status='taken' ORDER BY s.student_id, t.seq""").fetchall()
        strat = {(s, t) for s, t in con.execute("SELECT student_id, test_id FROM strategy_plan")}
    students: dict = {}
    for sid, name, persona, aid, tid, tname, seq, st in rows:
        s = students.setdefault(sid, {"student_id": sid, "name": name, "persona": persona, "attempts": [], "strategies": []})
        s["attempts"].append({"attempt_id": aid, "test_id": tid, "test": tname})
    for sid, s in students.items():
        s["strategies"] = [t for (x, t) in sorted(strat) if x == sid]
    return {"students": list(students.values())}


def attempt_page(aid: str) -> dict | None:
    with db.connect() as con:
        head = con.execute(
            """SELECT a.attempt_id, a.test_id, t.name, t.kind, t.duration_min, s.student_id, s.name, s.persona
               FROM attempt a JOIN test t USING (test_id) JOIN student s USING (student_id) WHERE a.attempt_id=%s""", (aid,)).fetchone()
        if not head:
            return None
        sm = con.execute("SELECT totals, sections, concepts, diagnoses, behaviour FROM test_summary WHERE attempt_id=%s", (aid,)).fetchone()
        ins = con.execute("SELECT headline, findings, actions, verified, prompt_tokens, prompt_text, checks, source "
                          "FROM test_insight WHERE attempt_id=%s", (aid,)).fetchone()
        cards = [dict(zip(["q", "diagnosis", "saveable", "ai_used", "card"], r)) for r in con.execute(
            "SELECT question_id, diagnosis, minutes_saveable, ai_used, card FROM question_card WHERE attempt_id=%s "
            "ORDER BY length(question_id), question_id", (aid,))]
        photos = {q: n for q, n in con.execute("SELECT question_id, count(*) FROM rough_work_ref WHERE attempt_id=%s "
                                               "AND status='accepted' GROUP BY 1", (aid,))}
    if not sm:
        return None
    d = dict(zip(["attempt_id", "test_id", "test", "kind", "duration", "student_id", "student", "persona"], head))
    d["totals"], d["sections"], d["concepts"], d["diagnoses"], d["behaviour"] = sm
    sinks = sorted((c for c in cards if c["saveable"] > 0), key=lambda c: -c["saveable"])[:8]
    d["time_sinks"] = [{"q": c["q"], "line": c["card"]["line"], "saveable": c["saveable"], "time_s": c["card"]["time_s"],
                        "median_s": c["card"]["class_median_s"], "diagnosis": DIAG_LABEL[c["diagnosis"]],
                        "photo": photos.get(c["q"], 0) > 0} for c in sinks]
    mistakes = [c for c in cards if c["diagnosis"] in MISTAKES]
    mistakes.sort(key=lambda c: (MISTAKES.index(c["diagnosis"]), c["card"]["time_s"] * -1))
    d["mistakes"] = [{"q": c["q"], "concept": c["card"]["concept"].replace("_", " "), "diagnosis": DIAG_LABEL[c["diagnosis"]],
                      "line": c["card"]["line"], "ai": c["ai_used"], "ignored": c["card"]["ignored_ai"]} for c in mistakes]
    d["saveable_total"] = d["totals"]["saveable_min"]
    d["over_time"] = over_time(d["student_id"], d["test_id"])
    d["plan_check"] = plan_check(d["student_id"], d["test_id"])
    if ins:
        h, f, a, ver, ptok, ptxt, checks, src = ins
        d["insight"] = {"headline": h, "findings": f, "actions": [{**x, "help": ACTION_HELP.get(x["action_id"], "")} for x in a],
                        "verified": ver, "prompt_tokens": ptok, "prompt_text": ptxt, "checks": checks, "source": src}
    return d


def profile_page(sid: str) -> dict | None:
    with db.connect() as con:
        st = con.execute("SELECT name, persona FROM student WHERE student_id=%s AND NOT is_background", (sid,)).fetchone()
        snaps = con.execute("SELECT t.test_id, t.name, t.seq, p.snapshot FROM profile_snapshot p JOIN test t USING (test_id) "
                            "WHERE p.student_id=%s ORDER BY t.seq", (sid,)).fetchall()
    if not st or not snaps:
        return None
    tests = [{"test_id": t, "name": n} for t, n, _, _ in snaps]
    S = {t: s for t, _, _, s in snaps}

    def series(kind, key):
        out = []
        for t in tests:
            d = S[t["test_id"]][kind].get(key)
            out.append(None if not d or d["c"] == 0 else d)
        return out

    def names(kind):
        return {n for t in tests for n, d in S[t["test_id"]][kind].items() if d["seen"] or d["st"] != "new"}

    def rows(kind, with_spark=False):
        out = []
        for n in names(kind):
            ser = series(kind, n)
            last = next((d for d in reversed(ser) if d), None)
            r = {"name": n.replace("_", " "), "series": ser, "last": last["st"] if last else "new",
                 "points": [d["v"] if d else None for d in ser], "seen": last["seen"] if last else 0}
            out.append(r)
        out.sort(key=lambda r: (STATUS_ORDER[r["last"]], r["name"]))
        return out

    judged = [{"test": t["name"], **j} for t in tests for j in S[t["test_id"]].get("judged", [])]
    given = [{"test": t["name"], **g} for t in tests for g in S[t["test_id"]].get("given", [])]
    return {"student_id": sid, "student": st[0], "persona": st[1], "tests": tests,
            "traits": rows("traits"), "skills": rows("skills"), "concepts": rows("concepts"),
            "judged": judged, "given": given,
            "sizes": [{"test": t["name"], "rows": S[t["test_id"]]["rows"], "bytes": S[t["test_id"]]["bytes"]} for t in tests],
            "headlines": [{"test": t["name"], "headline": S[t["test_id"]]["headline"]} for t in tests],
            "sections": {t["name"]: S[t["test_id"]]["sections"] for t in tests}}


def strategy_page(sid: str, test: str) -> dict | None:
    with db.connect() as con:
        r = con.execute(
            """SELECT p.candidates, p.chosen, p.why, p.prompt_text, p.prompt_tokens, p.validation, p.source, p.model_view,
                      p.followed, p.followed_detail, s.name, s.persona, t.name, t.duration_min, p.created_at
               FROM strategy_plan p JOIN student s USING (student_id) JOIN test t USING (test_id)
               WHERE p.student_id=%s AND p.test_id=%s""", (sid, test)).fetchone()
    if not r:
        return None
    cands, chosen, why, prompt, ptok, val, src, mv, fol, fd, sname, persona, tname, dur, created = r
    plan = next(c for c in cands if c["id"] == chosen["chosen"])
    review = rules()["strategy"]["review_min"] if chosen["endgame"] == "review5" else 0
    total = sum(chosen["time_box_min"].values()) + review
    bars = [{"section": s, "min": chosen["time_box_min"][s], "pct": round(100 * chosen["time_box_min"][s] / dur, 1)}
            for s in chosen["section_order"]]
    if review:
        bars.append({"section": "Review", "min": review, "pct": round(100 * review / dur, 1)})
    extra = strategy_extra(sid, test, chosen, mv)
    models = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "template": "code template (no model)", "sample": "sample plan"}
    return {**extra, "student_id": sid, "student": sname, "persona": persona, "test_id": test, "test": tname, "duration": dur,
            "candidates": cands, "chosen": chosen, "plan": plan, "why": why.split("\n") if why else [], "prompt": prompt,
            "prompt_tokens": ptok, "validation": val, "source": src, "bars": bars, "total_min": total,
            "rules": [{"id": x, "help": RULE_HELP.get(x, "")} for x in chosen["rules"]],
            "budget": rules()["tokens"]["prompt_budget"], "followed": fol, "followed_detail": fd, "generated": created.strftime("%Y-%m-%d %H:%M UTC"), "model": models.get(src, src),
            "previous_plan": previous_plan(sid, test),
            "profile_inputs": mv}


def system_page() -> dict:
    with db.connect() as con:
        ledger = [dict(zip(["type", "model", "mode", "calls", "hits", "input", "output", "cost"], r)) for r in con.execute(
            "SELECT prompt_type, model, ai_mode, count(*) FILTER (WHERE NOT cache_hit), count(*) FILTER (WHERE cache_hit), "
            "sum(input_tokens), sum(output_tokens), sum(cost_usd) FROM token_ledger GROUP BY 1,2,3 ORDER BY 1,2")]
        per_test = [dict(zip(["test", "calls", "hits", "input", "output", "cost"], r)) for r in con.execute(
            "SELECT test_id, count(*) FILTER (WHERE NOT cache_hit), count(*) FILTER (WHERE cache_hit), sum(input_tokens), "
            "sum(output_tokens), sum(cost_usd) FROM token_ledger GROUP BY 1 ORDER BY 1")]
        counts = {k: con.execute(q).fetchone()[0] for k, q in {
            "attempts": "SELECT count(*) FROM attempt", "chunks": "SELECT count(*) FROM telemetry_chunk",
            "events": "SELECT count(*) FROM attempt_event", "photos": "SELECT count(*) FROM rough_work_ref",
            "accepted photos": "SELECT count(*) FROM rough_work_ref WHERE status='accepted'",
            "cached AI outputs": "SELECT count(*) FROM ai_cache"}.items()}
        stages = [dict(zip(["test", "stage", "bundles", "rows", "seconds"], r)) for r in con.execute(
            "SELECT test_id, stage, count(*), sum(rows_written), sum(seconds) FROM stage_run GROUP BY 1,2 ORDER BY 1, min(finished_at)")]
    proof_path = Path(ROOT / "docs" / "token_proof.json")
    proof = json.loads(proof_path.read_text()) if proof_path.exists() else None
    hits, calls = sum(x["hits"] for x in ledger), sum(x["calls"] for x in ledger)
    return {"ledger": ledger, "per_test": per_test, "counts": counts, "stages": stages, "proof": proof,
            "hit_rate": round(100 * hits / (hits + calls)) if hits + calls else 0, "cache_hits": hits, "model_calls": calls,
            "chart": (ROOT / "docs" / "token_chart.png").exists(), "budget": rules()["tokens"]["prompt_budget"]}


def over_time(sid: str, test_id: str) -> list[dict]:
    """Profile rows whose status changed (or that were seen again) at this test, with the last fix tried."""
    with db.connect() as con:
        snaps = con.execute("SELECT t.test_id, t.seq, p.snapshot FROM profile_snapshot p JOIN test t USING (test_id) "
                            "WHERE p.student_id=%s ORDER BY t.seq", (sid,)).fetchall()
    cur = next((i for i, (t, _, _) in enumerate(snaps) if t == test_id), None)
    if cur is None:
        return []
    now, before = snaps[cur][2], (snaps[cur - 1][2] if cur else None)
    out = []
    for kind in ("traits", "skills", "concepts"):
        for name, d in now[kind].items():
            if d["c"] == 0:
                continue
            prev = before[kind].get(name) if before else None
            pst = prev["st"] if prev else "new"
            if d["st"] != pst or (d["st"] in ("open", "recurring") and d["seen"] and (not prev or d["seen"] != prev["seen"])):
                out.append({"kind": kind[:-1], "name": name.replace("_", " "), "status": d["st"], "was": pst, "seen": d["seen"],
                            "fix": d["act"], "followed": d["fol"]})
    out.sort(key=lambda r: (STATUS_ORDER[r["status"]], r["kind"] != "trait", r["name"]))
    return out[:12]


def how_page() -> dict:
    """Everything the How-it-works page needs: system numbers plus the three exact prompts."""
    d = system_page()
    from mindmap.analysis import s4_ruling
    with db.connect() as con:
        ins = con.execute("SELECT prompt_text, prompt_tokens FROM test_insight WHERE attempt_id='att_8812'").fetchone()
        st = con.execute("SELECT prompt_text, prompt_tokens FROM strategy_plan WHERE student_id='s_1042' AND test_id='GT4'").fetchone()
        item = next((i for i in s4_ruling.load_inputs(con, ["att_8812"]) if i["question_id"] == "Q14"), None)
    prompts = []
    if item:
        sy, us = s4_ruling.prompt_for(item)
        from mindmap.ai import tokens
        prompts.append({"name": "AI 1 · Question ruling (att_8812 Q14; the photo travels as an image)", "text": sy + "\n---\n" + us,
                        "tokens": tokens.count_text(sy) + tokens.count_text(us) + 966})
    if ins:
        prompts.append({"name": "AI 2 · Test insight (att_8812)", "text": ins[0], "tokens": ins[1]})
    if st:
        prompts.append({"name": "AI 3 · Pre-exam strategy (s_1042, GT4)", "text": st[0], "tokens": st[1]})
    d["prompts"] = prompts
    return d


RULE_WHY = {"cap_per_question": ("overruns_hard_questions", "you stick past 5 minutes on a question in {seen} of {n} tests"),
            "reserve_final_review": ("late_rush", "you rush the end in {seen} of {n} tests"),
            "no_blind_guess": ("fast_guessing", "you gave fast wrong answers in {seen} of {n} tests"),
            "keep_first_answer": ("second_guessing", "you changed right answers to wrong in {seen} of {n} tests")}


def strategy_extra(sid: str, test: str, chosen: dict, mv: dict) -> dict:
    """Section cards, 'actually spent' bars, per-rule reasons, watch-for tips, and what changed since the last plan."""
    with db.connect() as con:
        snaps = con.execute("SELECT t.test_id, p.snapshot FROM profile_snapshot p JOIN test t USING (test_id) WHERE p.student_id=%s ORDER BY t.seq", (sid,)).fetchall()
        summ = con.execute("SELECT t.test_id, t.name, s.sections, s.behaviour FROM test_summary s JOIN attempt a USING (attempt_id) JOIN test t USING (test_id) "
                           "WHERE a.student_id=%s AND t.status='taken' ORDER BY t.seq", (sid,)).fetchall()
        weak = con.execute("SELECT concept, mastery, status FROM concept_state WHERE student_id=%s AND status IN ('open','recurring') AND mastery<0.5 "
                           "ORDER BY mastery, times_seen DESC, concept LIMIT 3", (sid,)).fetchall()
        qmap = {c: q for c, q in con.execute("SELECT concept, question_id FROM question WHERE test_id=%s", (test,))}
        last_test = con.execute("SELECT test_id FROM test WHERE status='taken' AND kind='mock' ORDER BY seq DESC LIMIT 1").fetchone()[0]
        lab = {}
        for c in [w[0] for w in weak if w[0] in qmap]:          # only the concepts shown (was all 30: 60 round trips)
            row = con.execute("SELECT a.label, a.approach_id FROM approach a WHERE a.test_id=%s AND a.is_specified AND a.question_id IN "
                              "(SELECT question_id FROM question WHERE test_id=%s AND concept=%s)", (last_test, last_test, c)).fetchone()
            if row:
                tm = con.execute("SELECT approach_id, median_time_s FROM approach_timing WHERE test_id=%s AND question_id=%s",
                                 (last_test, row[1].split("_")[0])).fetchall()
                tt = {a: m for a, m in tm}
                spec = tt.get(row[1])
                others = [m for a, m in tt.items() if a != row[1] and not a.endswith("OTHER")]
                lab[c] = {"label": row[0], "saving_min": round((sum(others) / len(others) - spec) / 60, 1) if spec and others else None}
    n = len(snaps)
    latest = snaps[-1][1] if snaps else {"traits": {}, "skills": {}, "concepts": {}, "judged": []}
    cards = []
    for i, sec in enumerate(chosen["section_order"]):
        d = mv["sections"].get(sec, {})
        last_n = sum(1 for _, _, _, b in summ if b["nav_sections"] and b["nav_sections"][-1] == sec)
        first_n = sum(1 for _, _, _, b in summ if b["nav_sections"] and b["nav_sections"][0] == sec)
        reason = f"{round(100 * d.get('acc', 0))}% accuracy, pace {d.get('speed', 0):.1f}x class"
        if last_n >= 2:
            reason += f"; squeezed last in {last_n} of {len(summ)} tests"
        elif first_n >= 2:
            reason += f"; you started with it in {first_n} of {len(summ)} tests"
        cards.append({"n": i + 1, "section": sec, "acc": round(100 * d.get("acc", 0)), "class_acc": round(100 * d.get("class_acc", 0)),
                      "speed": round(d.get("speed", 0), 1), "reason": reason})
    spent = [{"test": name, "minutes": {k: v["time_min"] for k, v in secs.items()}} for _, name, secs, _ in summ[-3:]]
    reasons = []
    for r in chosen["rules"]:
        t = RULE_WHY.get(r)
        why = None
        if t and latest["traits"].get(t[0]):
            why = t[1].format(seen=latest["traits"][t[0]]["seen"], n=n)
        elif r == "defer_weak_concepts" and weak:
            why = "your weak concepts are " + ", ".join(c.replace("_", " ") for c, _, _ in weak)
        elif r == "start_strongest_section":
            why = f"{chosen['section_order'][0]} is your most accurate section against the class"
        reasons.append({"id": r, "why": why})
    watch = [{"concept": c.replace("_", " "), "mastery": round(float(m), 2), "status": st_, "question": qmap.get(c),
              "tip": (f"try {lab[c]['label']} first" + (f" (about {lab[c]['saving_min']} min faster for the class)" if lab[c]["saving_min"] and lab[c]["saving_min"] > 0 else "")) if c in lab else "revisit the basics"}
             for c, m, st_ in weak]
    return {"section_cards": cards, "spent": spent, "rule_reasons": reasons, "watch_for": watch,
            "last_judged": latest.get("judged", []), "n_tests": n}


PART_TEXT = {"order": "section order", "boxes": "time boxes", "cap": "per-question cap", "review": "final review time"}


def plan_check(sid: str, test_id: str) -> dict | None:
    """The plan this student had for this test (if any) and whether they followed it, part by part."""
    with db.connect() as con:
        r = con.execute("SELECT chosen, followed, followed_detail, source FROM strategy_plan WHERE student_id=%s AND test_id=%s", (sid, test_id)).fetchone()
    if not r or r[1] is None:
        return None
    chosen, followed, det, source = r
    return {"source": source, "followed": followed, "order": chosen["section_order"], "boxes": chosen["time_box_min"],
            "cap_min": chosen["per_question_cap_min"], "review_min": chosen.get("review_min"),
            "parts": [{"part": PART_TEXT[k], "ok": v} for k, v in det["parts"].items()],
            "max_question_min": det.get("max_question_min"), "profile_rows": det.get("profile_rows", [])}


def previous_plan(sid: str, test: str) -> dict | None:
    """The most recent EARLIER plan that has been checked against what the student actually did."""
    with db.connect() as con:
        r = con.execute("SELECT p.test_id, t.name, p.followed, p.followed_detail FROM strategy_plan p JOIN test t USING (test_id) "
                        "WHERE p.student_id=%s AND p.test_id<>%s AND p.followed IS NOT NULL ORDER BY p.created_at DESC LIMIT 1", (sid, test)).fetchone()
    if not r:
        return None
    return {"test": r[1], "followed": r[2], "parts": [{"part": PART_TEXT[k], "ok": v} for k, v in r[3]["parts"].items()],
            "profile_rows": r[3].get("profile_rows", [])}
