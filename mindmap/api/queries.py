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
               WHERE NOT s.is_background ORDER BY s.student_id, t.seq""").fetchall()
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
                      p.followed, p.followed_detail, s.name, s.persona, t.name, t.duration_min
               FROM strategy_plan p JOIN student s USING (student_id) JOIN test t USING (test_id)
               WHERE p.student_id=%s AND p.test_id=%s""", (sid, test)).fetchone()
    if not r:
        return None
    cands, chosen, why, prompt, ptok, val, src, mv, fol, fd, sname, persona, tname, dur = r
    plan = next(c for c in cands if c["id"] == chosen["chosen"])
    review = rules()["strategy"]["review_min"] if chosen["endgame"] == "review5" else 0
    total = sum(chosen["time_box_min"].values()) + review
    bars = [{"section": s, "min": chosen["time_box_min"][s], "pct": round(100 * chosen["time_box_min"][s] / dur, 1)}
            for s in chosen["section_order"]]
    if review:
        bars.append({"section": "Review", "min": review, "pct": round(100 * review / dur, 1)})
    return {"student_id": sid, "student": sname, "persona": persona, "test_id": test, "test": tname, "duration": dur,
            "candidates": cands, "chosen": chosen, "plan": plan, "why": why.split("\n") if why else [], "prompt": prompt,
            "prompt_tokens": ptok, "validation": val, "source": src, "bars": bars, "total_min": total,
            "rules": [{"id": x, "help": RULE_HELP.get(x, "")} for x in chosen["rules"]],
            "budget": rules()["tokens"]["prompt_budget"], "followed": fol, "followed_detail": fd,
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
