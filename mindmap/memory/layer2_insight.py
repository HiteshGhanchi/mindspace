"""Layer 2 test insight = AI CALL #2.

build_prompt()  summary -> compact lines with ids (+ last headline). This is the ONLY student content sent.
verify()        code re-checks every ref, target, number and the 20-word limit on the model's answer.
draft_insight() deterministic template answer: the recorded-fixture source and the fallback when both
                models fail verification.
run_bundle()    cache -> Haiku -> verify -> Sonnet retry -> template fallback -> test_insight.
"""
from __future__ import annotations

import re

from psycopg.types.json import Jsonb

from mindmap.ai import cache, ledger, tokens
from mindmap.ai.client import AIRequest, get_client
from mindmap.ai.prompts import insight as P
from mindmap.ai.schemas import Insight, parse_json
from mindmap.common import db
from mindmap.common.logging import get_logger
from mindmap.common.settings import rules, settings

log = get_logger("layer2_insight")
NUM = re.compile(r"\d+(?:\.\d+)?")


def norm(x: str) -> str:
    return str(float(x)).rstrip("0").rstrip(".")


def up(text: str) -> str:
    return text[:1].upper() + text[1:]


def numbers(text: str) -> set[str]:
    return {norm(n) for n in NUM.findall(text)}


def build_prompt(test: dict, summ: dict, prev_headline: str | None) -> tuple[str, str, dict]:
    """Returns (system, user_text, refs). refs: line id -> {cost, targets, kind, diag, text}.
    The prompt is capped by construction: if it would exceed tokens.prompt_budget, the lowest-priority
    lines (extra time sinks first, then extra wrong answers) are dropped until it fits."""
    budget = rules()["tokens"]["prompt_budget"]
    for n_sinks, n_wrong in [(rules()["time_sinks"]["send_max"], 4), (7, 4), (5, 3), (3, 3), (3, 2)]:
        system, user, refs = _render(test, summ, prev_headline, n_sinks, n_wrong)
        if tokens.count_text(system) + tokens.count_text(user) <= budget:
            break
    return system, user, refs


def _render(test: dict, summ: dict, prev_headline: str | None, send_max: int, n_wrong: int):
    t, refs, L = summ["totals"], {}, []
    L.append(f"TEST {test['test_id']} ({test['kind']}, {t['duration_min']} min) | marks {t['marks']}/{t['max_marks']} | "
             f"attempted {t['attempted']}/{t['questions']} | correct {t['correct']} | wrong {t['wrong']} | "
             f"unused time {summ['behaviour']['unused_min']} min")
    L.append("SECTIONS [cost = minutes over the class-typical time for the questions attempted]:")
    for i, (name, s) in enumerate(summ["sections"].items(), 1):
        rid = f"SEC{i}"
        refs[rid] = {"cost": s["over_min"], "targets": [name], "kind": "SEC", "diag": None, "text": ""}
        L.append(f"{rid} {name}: {s['correct']}/{s['attempted']} correct ({s['accuracy_pct']}%, class {s['class_acc_pct']}%), "
                 f"{s['time_min']}m vs {s['typical_min']}m typical [cost {s['over_min']}]")
    L.append("TIME SINKS [cost = saveable minutes]:")
    sent = [x for x in summ["time_sinks"] if x["qualifies"]][:send_max] or summ["time_sinks"][:3]
    for i, s in enumerate(sent, 1):
        rid = f"S{i}"
        refs[rid] = {"cost": s["cost_min"], "targets": [s["q"], s["concept"]], "kind": "S", "diag": s["diagnosis"],
                     "text": s["line"]}
        L.append(f"{rid} {s['q']} {s['concept']}: {round(s['time_s'] / 60, 1)}m vs {round(s['median_s'] / 60, 1)}m class median; "
                 f"{s['line'].split(': ', 1)[1]} [cost {s['cost_min']}]")
    L.append("WRONG ANSWERS [cost = minutes spent on that question]:")
    ranked = sorted(summ["wrong_items"], key=lambda w: (w["diagnosis"] != "sign_error", w["diagnosis"] != "concept_error",
                                                        -w["time_min"]))
    for i, w in enumerate(ranked[:n_wrong], 1):
        rid = f"M{i}"
        refs[rid] = {"cost": w["time_min"], "targets": [w["q"], w["concept"]], "kind": "M", "diag": w["diagnosis"],
                     "text": w["line"]}
        L.append(f"{rid} {w['q']} {w['concept']}: {w['line'].split(': ', 1)[1]} [cost {w['time_min']}]")
    b = summ["behaviour"]
    L.append("BEHAVIOUR [cost 0]:")
    bl = [("started with " + b["first_section"], "start")]
    if b["n_over_5min"]:
        bl.append((f"{b['n_over_5min']} questions took over 5 min", "overrun"))
    lt = b["late"]
    if lt["n"] >= 3 and lt["early_avg_s"]:
        bl.append((f"last 10 min: {lt['n']} questions, {lt['avg_s']}s average, {lt['acc_pct']}% correct "
                   f"(earlier: {lt['early_avg_s']}s average, {lt['early_acc_pct']}% correct)", "late"))
    if b["n_fast_wrong"]:
        bl.append((f"{b['n_fast_wrong']} wrong answers were fast (little work shown)", "fastwrong"))
    if b["n_right_to_wrong"]:
        bl.append((f"{b['n_right_to_wrong']} answers changed from right to wrong", "r2w"))
    for i, (text, tag) in enumerate(bl, 1):
        refs[f"B{i}"] = {"cost": 0.0, "targets": [], "kind": "B", "diag": tag, "text": text}
        L.append(f"B{i} {text}")
    L.append(f"PREVIOUS HEADLINE: {prev_headline!r}" if prev_headline else "PREVIOUS HEADLINE: none")
    return P.SYSTEM, "\n".join(L), refs


def verify(ins: Insight, refs: dict, user_text: str, test_id: str, prev: str | None) -> list[dict]:
    checks = []

    def add(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    words = len(ins.headline.split())
    add("headline <= 20 words", words <= 20, f"{words} words")
    add("headline is new", not prev or ins.headline.strip() != prev.strip())
    bad = [e for f in ins.findings for e in f.evidence if e not in refs]
    add("every evidence ref exists in the prompt", not bad, f"unknown: {bad}" if bad else f"{sum(len(f.evidence) for f in ins.findings)} refs")
    bad_t = []
    for f in ins.findings:
        allowed = {test_id} | {t for e in f.evidence if e in refs for t in refs[e]["targets"]}
        if f.target not in allowed:
            bad_t.append(f.target)
    add("finding targets come from their evidence lines", not bad_t, f"bad: {bad_t}" if bad_t else "")
    bad_i = []
    for f in ins.findings:
        want = round(sum(refs[e]["cost"] for e in f.evidence if e in refs), 1)
        if abs(f.impact_min - want) > 0.11:
            bad_i.append((f.target, f.impact_min, want))
    add("impact_min equals the sum of cited [cost] values", not bad_i, f"mismatch (claimed, expected): {bad_i}" if bad_i else "")
    allowed_nums = numbers(user_text)
    said = ins.headline + " " + " ".join(f.text for f in ins.findings)
    extra = sorted(numbers(said) - allowed_nums)
    add("every number in the text appears in the prompt", not extra, f"not in prompt: {extra}" if extra else "")
    qs_prompt, qs_said = set(re.findall(r"Q\d+", user_text)), set(re.findall(r"Q\d+", said))
    add("no question mentioned that is not listed", qs_said <= qs_prompt, f"{sorted(qs_said - qs_prompt)}" if qs_said - qs_prompt else "")
    bad_a = [a.target for a in ins.actions if a.target not in user_text]
    add("action targets appear in the prompt", not bad_a, f"bad: {bad_a}" if bad_a else "")
    return checks


def draft_insight(test_id: str, summ: dict, refs: dict, prev: str | None = None) -> dict:
    """Deterministic insight from the refs (template). Everything it cites verifies by construction."""
    S = sorted((i for i, r in refs.items() if r["kind"] == "S"), key=lambda i: -refs[i]["cost"])
    M = sorted((i for i, r in refs.items() if r["kind"] == "M"), key=lambda i: -refs[i]["cost"])
    SEC = sorted((i for i, r in refs.items() if r["kind"] == "SEC"), key=lambda i: -refs[i]["cost"])
    B = {r["diag"]: i for i, r in refs.items() if r["kind"] == "B"}
    methods = [i for i in S if refs[i]["diag"] == "inefficient_method"]
    sinks = [i for i in S if refs[i]["diag"] not in ("inefficient_method",)]
    secs = list(summ["sections"])
    cand, F = {}, lambda t, tgt, ev, txt, c: {"type": t, "target": tgt, "evidence": ev, "impact_min": round(sum(refs[e]["cost"] for e in ev), 1), "text": txt, "confidence": c}
    if methods:
        r = refs[methods[0]]; cand["method"] = F("method", r["targets"][1], [methods[0]], r["text"] + ".", 0.9)
    if SEC and refs[SEC[0]]["cost"] >= 5:
        r = refs[SEC[0]]; s = summ["sections"][r["targets"][0]]
        cand["pacing"] = F("pacing", r["targets"][0], [SEC[0]], f"{r['targets'][0]}: {s['time_min']}m used vs {s['typical_min']}m typical.", 0.88)
    if "late" in B:
        cand["habit"] = F("habit", test_id, [B["late"]], up(refs[B["late"]]["text"]) + ".", 0.85)
    deep = [i for i in M if refs[i]["diag"] in ("sign_error", "concept_error")]
    if deep:
        r = refs[deep[0]]; cand["concept_gap"] = F("concept_gap", r["targets"][1], [deep[0]], r["text"] + ".", 0.86)
    elif M:
        r = refs[M[0]]; cand["careless3"] = F("careless", r["targets"][1], [M[0]], r["text"] + ".", 0.8)
    if "fastwrong" in B:
        cand["careless"] = F("careless", test_id, [B["fastwrong"]], up(refs[B["fastwrong"]]["text"]) + ".", 0.84)
    if "r2w" in B:
        cand["careless2"] = F("careless", test_id, [B["r2w"]], up(refs[B["r2w"]]["text"]) + ".", 0.84)
    if sinks and not methods and refs[sinks[0]]["cost"] >= 1.0:
        r = refs[sinks[0]]; cand["time_sink"] = F("time_sink", r["targets"][0], [sinks[0]], r["text"] + ".", 0.85)
    best = max(summ["sections"].items(), key=lambda kv: kv[1]["accuracy_pct"])
    if best[1]["accuracy_pct"] >= 60:
        sid = f"SEC{secs.index(best[0]) + 1}"
        cand["strength"] = F("strength", best[0], [sid], f"{best[0]}: {best[1]['accuracy_pct']}% correct, ahead of the class.", 0.8)
    order = ["method", "pacing", "habit", "concept_gap", "careless", "careless2", "careless3", "time_sink", "strength"]
    findings = [cand[k] for k in order if k in cand][:4]
    pieces = []
    if "pacing" in cand:
        pieces.append(f"{cand['pacing']['target']} ran {refs[cand['pacing']['evidence'][0]]['cost']} min over the typical pace")
    if "method" in cand:
        pieces.append(f"{refs[methods[0]]['targets'][0]}'s method cost {refs[methods[0]]['cost']} min")
    if "habit" in cand:
        pieces.append("a late rush hurt accuracy")
    if "concept_gap" in cand and len(pieces) < 2:
        pieces.append(f"{cand['concept_gap']['target'].replace('_', ' ')} errors need repair")
    if "careless" in cand and len(pieces) < 2:
        pieces.append("fast guesses lost marks")
    if "careless2" in cand and len(pieces) < 2:
        pieces.append("right answers were changed to wrong")
    if "time_sink" in cand and len(pieces) < 2 and refs[cand["time_sink"]["evidence"][0]]["cost"] >= 1.0:
        pieces.append(f"{cand['time_sink']['target']} overran by {refs[cand['time_sink']['evidence'][0]]['cost']} min")
    base = up(" and ".join(pieces[:2]) or f"{test_id} was a steady attempt") + "."
    variants = [base] + [v + base[0].lower() + base[1:] for v in
                         ("Still the main issue: ", "No change yet: ", "Again this test: ", "Still not fixed: ")]
    headline = next((h for h in variants if not prev or h.strip() != prev.strip()), variants[-1])
    actions = []
    sign = next((m for m in M if refs[m]["diag"] == "sign_error"), None)
    prio = []
    if "method" in cand:
        prio.append(("practice_method", cand["method"]["target"]))
    if sign:
        prio.append(("recheck_signs", refs[sign]["targets"][1]))
    if "pacing" in cand:
        prio.append(("timebox", cand["pacing"]["target"]))
    if "careless" in cand:
        prio.append(("no_blind_guess", test_id))
    if "careless2" in cand:
        prio.append(("keep_first_answer", test_id))
    if "concept_gap" in cand:
        prio.append(("drill_concept", cand["concept_gap"]["target"]))
    prio.append(("final_review", test_id))
    for aid, tgt in prio:
        if aid not in [a["action_id"] for a in actions]:
            actions.append({"action_id": aid, "target": tgt})
    return {"headline": headline, "findings": findings, "actions": actions[:3]}


def run_bundle(test_id: str, attempt_ids: list[str], client=None) -> int:
    ai = rules()["ai"]
    client, version = client or get_client(), ai["prompt_versions"]["insight"]
    main_model, retry_model = settings().ai_model_main, settings().ai_model_retry
    stats = {"hit": 0, "haiku": 0, "sonnet": 0, "template": 0}
    n = 0
    with db.connect() as con:
        test = dict(zip(["test_id", "kind", "seq"], con.execute("SELECT test_id, kind, seq FROM test WHERE test_id=%s",
                                                                (test_id,)).fetchone()))
        for a, sid in con.execute("SELECT a.attempt_id, a.student_id FROM attempt a JOIN student s USING (student_id) "
                                  "WHERE a.attempt_id = ANY(%s) AND NOT s.is_background ORDER BY 1", (attempt_ids,)).fetchall():
            cols = ["totals", "sections", "concepts", "diagnoses", "time_sinks", "behaviour", "wrong_items"]
            row = con.execute(f"SELECT {', '.join(cols)} FROM test_summary WHERE attempt_id=%s", (a,)).fetchone()
            if row is None:                      # attempt not analysed yet (e.g. a web-exam attempt)
                continue
            summ = dict(zip(cols, row))
            prev = con.execute(
                """SELECT i.headline FROM test_insight i JOIN attempt x USING (attempt_id) JOIN test t ON t.test_id=x.test_id
                   WHERE x.student_id=%s AND t.seq < %s ORDER BY t.seq DESC LIMIT 1""", (sid, test["seq"])).fetchone()
            prev = prev[0] if prev else None
            system, user, refs = build_prompt(test, summ, prev)
            subject, ihash = f"{a}:insight", cache.input_hash(version, main_model, system, user)
            hit = cache.get(con, subject, "insight", ihash, version)
            if hit:
                _store(con, a, hit, system + "\n---\n" + user)
                ledger.record(con, subject=subject, test_id=test_id, prompt_type="insight", model=hit["source_model"],
                              mode=client.mode, input_tokens=0, output_tokens=0, cache_hit=True)
                stats["hit"] += 1
                n += 1
                continue

            def ask(model):
                r = AIRequest("insight", subject, model, system, user, [], ai["max_output_tokens"])
                resp = client.complete_many([r])[r.custom_id]
                if isinstance(resp, Exception):
                    return None, [{"check": "call", "ok": False, "detail": str(resp)}]
                ledger.record(con, subject=subject, test_id=test_id, prompt_type="insight", model=model, mode=resp.mode, provider=resp.provider,
                              input_tokens=resp.input_tokens, output_tokens=resp.output_tokens, is_retry=model == retry_model)
                try:
                    ins = Insight.model_validate(parse_json(resp.text))
                except Exception as exc:
                    return None, [{"check": "schema", "ok": False, "detail": str(exc).splitlines()[0][:120]}]
                return ins, [{"check": "schema valid", "ok": True, "detail": ""}] + verify(ins, refs, user, test_id, prev)

            out = None
            for model, tier in ((main_model, "haiku"), (retry_model, "sonnet")):
                stats[tier] += 1
                ins, checks = ask(model)
                if ins is not None and all(c["ok"] for c in checks):
                    out = {"insight": ins.model_dump(), "checks": checks, "source": tier, "source_model": model}
                    break
                log.info("insight %s failed verification on %s: %s", a, tier,
                         "; ".join(f"{c['check']} ({c['detail']})" for c in checks if not c["ok"]))
            if out is None:
                stats["template"] += 1
                d = draft_insight(test_id, summ, refs, prev)
                ins = Insight.model_validate(d)
                out = {"insight": ins.model_dump(), "checks": [{"check": "schema valid", "ok": True, "detail": ""}]
                       + verify(ins, refs, user, test_id, prev), "source": "template", "source_model": "template"}
            if out["source"] != "template":            # never cache a fallback: a transient AI failure must not become permanent
                cache.put(con, subject, "insight", ihash, version, out, out["source_model"])
            _store(con, a, out, system + "\n---\n" + user)
            n += 1
        con.commit()
    log.info("%s insight: %s", test_id, stats)
    return n


def _store(con, attempt_id: str, out: dict, prompt: str) -> None:
    i = out["insight"]
    con.execute(
        """INSERT INTO test_insight (attempt_id, headline, findings, actions, verified, prompt_text, prompt_tokens, checks, source)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (attempt_id) DO UPDATE SET headline=EXCLUDED.headline,
           findings=EXCLUDED.findings, actions=EXCLUDED.actions, verified=EXCLUDED.verified,
           prompt_text=EXCLUDED.prompt_text, prompt_tokens=EXCLUDED.prompt_tokens, checks=EXCLUDED.checks,
           source=EXCLUDED.source""",
        (attempt_id, i["headline"], Jsonb(i["findings"]), Jsonb(i["actions"]), all(c["ok"] for c in out["checks"]),
         prompt, tokens.count_text(prompt), Jsonb(out["checks"]), out["source"]))
