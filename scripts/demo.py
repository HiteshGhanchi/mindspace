"""Narrated end-to-end walkthrough:  make demo   (python -m scripts.demo [--no-ui])

Runs ingestion -> photos -> S1..S6 -> Layer 2 -> Layer 3 -> GT4 strategy -> token proof, and follows ONE
record (att_8812, Q14, Aarav's substitution-instead-of-king's-property) through every step.
Every step is resumable: a second run skips finished work and makes zero new AI calls.
Assumes `make up` and `make seed` were run. AI_MODE=recorded (default) | live | batch.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import threading
import time
import webbrowser
from pathlib import Path

from mindmap.ai import ledger_report, tokens
from mindmap.analysis import s4_ruling
from mindmap.common import db
from mindmap.common.settings import ROOT, rules, settings
from mindmap.ingestion import run as ing
from mindmap.orchestrator.run import run_test
from mindmap.strategy import run as strategy_run

ATT, QID, SID = "att_8812", "Q14", "s_1042"
URL = "http://127.0.0.1:8000"
STAGES_A = ["s1_facts", "s2_class_stats", "s3_triage", "s4_ruling", "s5_approach", "s6_cards", "l2_summary"]
STAGES_B = ["l2_insight", "l3_profile"]
T0 = time.time()


def h(n: int, title: str) -> None:
    print(f"\n{'=' * 100}\n STEP {n}: {title}   [{time.time() - T0:.0f}s]\n{'=' * 100}")


def say(msg: str) -> None:
    print(f"\n# {msg}")


def follow(msg: str) -> None:
    print(f"  >> {ATT} {QID}: {msg}")


def one(con, sql, *a):
    return con.execute(sql, a).fetchone()


def taken_tests(con) -> list[str]:
    return [r[0] for r in con.execute("SELECT test_id FROM test WHERE status='taken' ORDER BY seq")]


def quiet(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*a, **k)
    return buf.getvalue()


def step_ingest() -> None:
    h(1, "Telemetry ingestion (device -> pre-signed upload -> MinIO -> queue -> event writer -> Postgres)")
    with db.connect() as con:
        total, done = one(con, "SELECT count(*), count(*) FILTER (WHERE status='submitted') FROM attempt")
    if done < total:
        say(f"{total - done} of {total} attempts not ingested yet. Running the full ingest (about 2 minutes: 6,700 chunks).")
        ing.ingest_all()
    else:
        say(f"All {total} attempts are already ingested; skipping the upload (idempotent). Showing the stored result.")
    with db.connect() as con:
        n_ev, n_ch = one(con, "SELECT (SELECT count(*) FROM attempt_event), (SELECT count(*) FROM telemetry_chunk)")
        say(f"Postgres holds {n_ev:,} events in {n_ch:,} chunks.")
        for r in con.execute("SELECT seq_no, chunk_no, type, question_id, client_ts::time, payload FROM attempt_event "
                             "WHERE attempt_id=%s AND question_id=%s ORDER BY seq_no", (ATT, QID)):
            follow(f"attempt_event {r}")
        cs, sf, st = one(con, "SELECT chunk_no, seq_from, seq_to FROM telemetry_chunk WHERE attempt_id=%s AND seq_from<=12 AND seq_to>=12", ATT)
        before = one(con, "SELECT count(*) FROM attempt_event WHERE attempt_id=%s", ATT)[0]
    say(f"Idempotency: the device retries chunk {cs} ({sf}-{st}) of {ATT}, as after a lost acknowledgement.")
    chunk = next(c for c in ing.persona_chunks(ATT) if c["chunk_no"] == cs)
    time.sleep(1.1)
    ing.DirectUploader().upload(chunk)
    res = ing.pump()
    with db.connect() as con:
        after = one(con, "SELECT count(*) FROM attempt_event WHERE attempt_id=%s", ATT)[0]
    print(f"  writer: duplicate_chunk={res['duplicate_chunk']} ok={res['ok']} | events before {before}, after {after} -> unchanged: {before == after}")
    say("Offline gap: s_2077's GT1 attempt lost connection for 10 minutes; chunks arrived late and out of order, nothing lost:")
    with db.connect() as con:
        print("  ", ing.completeness(con, "att_8912"))


def step_photos() -> None:
    h(2, "Rough-work photos (one call for pre-signed links -> MinIO -> photo queue -> intake: size/type, blur/blank, pHash)")
    manifest = json.loads((ROOT / "photos" / "manifest.json").read_text())
    with db.connect() as con:
        have = one(con, "SELECT count(*) FROM rough_work_ref")[0]
    if have < len(manifest):
        say(f"{have} of {len(manifest)} photos ingested. Uploading.")
        ing.ingest_photos_all()
    else:
        say(f"All {len(manifest)} photos already ingested ({sum(e['is_real'] for e in manifest)} real handwritten, the rest generated placeholders).")
    with db.connect() as con:
        for r in con.execute("SELECT status, coalesce(quality,'-'), count(*) FROM rough_work_ref GROUP BY 1,2 ORDER BY 1,2"):
            print("  ", r)
        follow("rough_work_ref " + str(one(con, "SELECT photo_id, status, quality, blur_score, phash, is_real FROM rough_work_ref "
                                           "WHERE attempt_id=%s AND question_id=%s AND slot=1", ATT, QID)))
        print("  intake edge cases on this attempt:", con.execute(
            "SELECT question_id || ' slot ' || slot || ': ' || status || ' (' || coalesce(reason,'ok') || ')' FROM rough_work_ref "
            "WHERE attempt_id=%s AND status<>'accepted' ORDER BY 1", (ATT,)).fetchall())


def step_analysis() -> None:
    h(3, "Analysis stages run by the orchestrator (plays Argo): bundles of 100, barriers between stages")
    with db.connect() as con:
        tests = taken_tests(con)
    for i, t in enumerate(tests):
        if i == 0:
            run_test(t, STAGES_A)
        else:
            out = quiet(run_test, t, STAGES_A)
            ran = sum("fan-out" in l and "ran 0" not in l or "single job" in l for l in out.splitlines())
            print(f"== {t}: {len(STAGES_A)} stages complete ({ran} had work to do, the rest were already done)")
    with db.connect() as con:
        say(f"Following {ATT} {QID} through the stages")
        c = dict(zip(["time_sec", "visits", "visit_order", "final_answer", "status", "answer_changes"], one(
            con, "SELECT time_sec, visits, visit_order, final_answer, status, answer_changes FROM question_fact WHERE attempt_id=%s AND question_id=%s", ATT, QID)))
        follow(f"S1 fact: {c}")
        n, pct, med = one(con, "SELECT n_attempts, pct_correct, median_time_correct_s FROM class_stat WHERE test_id='GT1' AND question_id=%s", QID)
        follow(f"S2 class stat (200 class students): {pct}% correct, median time of correct solvers {med:.0f}s")
        follow("S3 triage: " + str(one(con, "SELECT time_ratio, speed_bucket, labels, has_photo, selected FROM triage WHERE attempt_id=%s AND question_id=%s", ATT, QID)))
        item = next(i for i in s4_ruling.load_inputs(con, [ATT]) if i["question_id"] == QID)
        system, user = s4_ruling.prompt_for(item)
        img = sum(tokens.image_tokens(w, h_, rules()["ai"]["image_max_side"]) for _, w, h_ in s4_ruling.fetch_images(item))
        say("AI CALL #1 (ruling). The complete prompt, printed once. The photo is attached as an image; nothing else from the student:")
        print("--- system ---\n" + system + "\n--- user ---\n" + user)
        print(f"--- {tokens.count_text(system)} system + {tokens.count_text(user)} text + {img} image = {tokens.count_text(system) + tokens.count_text(user) + img} tokens ---")
        r = one(con, "SELECT approach_id, matches_specified, error_type, confidence, model FROM ai_ruling WHERE attempt_id=%s AND question_id=%s", ATT, QID)
        follow(f"S4 ruling (validated by Pydantic, approach_id checked against the list): {r}")
        for a, lab, nn, m in con.execute("SELECT t.approach_id, ap.label, t.n_correct, t.median_time_s FROM approach_timing t JOIN approach ap "
                                         "ON ap.test_id=t.test_id AND ap.approach_id=t.approach_id WHERE t.test_id='GT1' AND t.question_id=%s ORDER BY 4", (QID,)):
            print(f"     S5 {a:<10} {lab:<16} n={nn:<3} median {m:.0f}s")
        card = one(con, "SELECT card FROM question_card WHERE attempt_id=%s AND question_id=%s", ATT, QID)[0]
        follow(f"S6 card: \"{card['line']}\"")
        print(f"     = {card['time_s']}s - {card['approach']['specified_median_s']:.0f}s (king's property median) = "
              f"{card['time_s'] - card['approach']['specified_median_s']:.0f}s = {card['saveable_min']} min, computed by code")
        say("Guardrails: AI readings that were ignored because they were unsure or contradicted the logged facts:")
        for a, q, why in con.execute("SELECT attempt_id, question_id, card->>'ignored_ai' FROM question_card WHERE card->>'ignored_ai' IS NOT NULL ORDER BY 1"):
            print(f"   {a} {q}: {why}")


def ensure_fixtures(kind: str) -> None:
    if settings().ai_mode != "recorded":
        return
    d = ROOT / "fixtures" / kind
    if not d.exists() or len(list(d.glob("*.haiku.json"))) < 3:
        say(f"Recorded mode and no fixtures/{kind} yet: generating them from this run's own tables (synthesised, see the file headers).")
        if kind == "insight":
            from seed import insights
            insights.main()
        else:
            from seed import strategies
            strategies.main("GT4")


def step_memory() -> None:
    h(4, "Memory: Layer 2 summary (code) + insight (AI call #2), then Layer 3 profile (code), tests applied in order")
    ensure_fixtures("insight")
    with db.connect() as con:
        tests = taken_tests(con)
    for t in tests:
        out = quiet(run_test, t, STAGES_B)
        bad = [l for l in out.splitlines() if "NOT COMPLETE" in l]
        print(f"== {t}: insight + profile {'applied' if not bad else 'FAILED'}")
    with db.connect() as con:
        tot, sec, sinks = one(con, "SELECT totals, sections, time_sinks FROM test_summary WHERE attempt_id=%s", ATT)
        say(f"Layer 2 summary for {ATT} (code): marks {tot['marks']}/{tot['max_marks']}, {tot['saveable_min']} min saveable")
        for n, s in sec.items():
            print(f"   {n:<10} {s['correct']}/{s['attempted']} correct, {s['time_min']}m used vs {s['typical_min']}m typical (+{s['over_min']}m)")
        for s in sinks[:3]:
            print(f"   sink {s['q']}: {s['line']}")
        prompt, ptok, head, find, acts, ver, src = one(con, "SELECT prompt_text, prompt_tokens, headline, findings, actions, verified, source FROM test_insight WHERE attempt_id=%s", ATT)
        say(f"AI CALL #2 (insight). The complete prompt, printed once ({ptok} tokens; budget {rules()['tokens']['prompt_budget']}). Summary lines only:")
        print(prompt)
        say(f"Insight returned by {src}, verified by code = {ver}:")
        print(f"   headline: {head}")
        for f in find:
            print(f"   [{f['type']}] {f['text']} (impact {f['impact_min']} min, evidence {f['evidence']})")
        print("   actions:", [f"{a['action_id']}:{a['target']}" for a in acts])
        follow(f"the Q14 finding above becomes profile row method_selection for {SID}:")
        say(f"Layer 3 profile for {SID} after each test (status chip, times seen). Always 44 rows:")
        snaps = {t: s for t, s in con.execute("SELECT test_id, snapshot FROM profile_snapshot WHERE student_id=%s", (SID,))}
        print(f"   {'':<26}" + "".join(f"{t:<15}" for t in tests))
        print(f"   {'rows / bytes':<26}" + "".join(f"{snaps[t]['rows']}/{snaps[t]['bytes']:<10}" for t in tests))
        for kind, name in (("skills", "method_selection"), ("skills", "sign_care"), ("traits", "overruns_hard_questions"), ("traits", "late_rush")):
            print(f"   {name:<26}" + "".join(f"{snaps[t][kind][name]['st'] + ' ' + str(snaps[t][kind][name]['seen']) + 'x':<15}" for t in tests))
        print("   actions judged:", [f"{j['action']} -> {'followed' if j['followed'] else 'NOT followed'}" for t in tests for j in snaps[t]["judged"]][:4], "...")
        k3 = {t: s for t, s in con.execute("SELECT test_id, snapshot FROM profile_snapshot WHERE student_id='s_3110'")}
        say("s_3110 (improver): weak concepts going open -> improving -> resolved:")
        for c in ("rotational_motion", "thermodynamics", "electrochemistry"):
            print(f"   {c:<20}" + " -> ".join(k3[t]["concepts"][c]["st"] for t in tests))


def step_strategy() -> None:
    h(5, "Pre-exam strategy for GT4 (planner = code, AI call #3, validator = code)")
    with db.connect() as con:
        n = one(con, "SELECT count(*) FROM strategy_plan")[0]
    ensure_fixtures("strategy")
    res = strategy_run.run("GT4")
    print("  ", res)
    with db.connect() as con:
        cands, chosen, prompt, ptok, val, src = one(con, "SELECT candidates, chosen, prompt_text, prompt_tokens, validation, source FROM strategy_plan "
                                                    "WHERE student_id=%s AND test_id='GT4'", SID)
        say("Planner: 72 plans (6 orders x 3 time-box options x 2 caps x 2 endgame rules) scored; top 3 for s_1042:")
        from mindmap.ai.prompts.strategy import plan_line
        for c in cands:
            print("   " + plan_line(c))
        say(f"AI CALL #3 (strategy). The complete prompt, printed once ({ptok} tokens; budget {rules()['tokens']['prompt_budget']}):")
        print(prompt)
        say(f"Plan returned by {src}:")
        print(json.dumps(chosen, indent=2))
        print(f"   code validation: {sum(c['ok'] for c in val)}/{len(val)} checks passed")
        for sid, s2 in con.execute("SELECT student_id, source FROM strategy_plan ORDER BY 1"):
            print(f"   {sid}: plan written by {s2}")


def step_proof() -> None:
    h(6, "Token proof: ledger, budget, tokens-vs-tests chart, and the cache")
    from scripts import token_chart
    token_chart.main()
    from mindmap.memory import layer2_insight
    with db.connect() as con:
        before = one(con, "SELECT count(*) FROM token_ledger WHERE NOT cache_hit")[0]
        persona = {}
        for t, a in con.execute("SELECT a.test_id, a.attempt_id FROM attempt a JOIN student s USING (student_id) WHERE NOT s.is_background ORDER BY 1,2"):
            persona.setdefault(t, []).append(a)
    say("Cache proof: run all three AI stages again for every student and test.")
    for t, ids in persona.items():
        quiet(s4_ruling.run_bundle, t, ids)
        quiet(layer2_insight.run_bundle, t, ids)
    quiet(strategy_run.run, "GT4")
    with db.connect() as con:
        after, hits = one(con, "SELECT count(*) FILTER (WHERE NOT cache_hit), count(*) FILTER (WHERE cache_hit) FROM token_ledger")
    print(f"  new model calls: {after - before}   (cache hits so far: {hits})")
    assert after == before, "a re-run made new AI calls"


def main() -> None:
    no_ui = "--no-ui" in sys.argv
    print(f"Student Mindmap demo   AI_MODE={settings().ai_mode}")
    with db.connect() as con:
        if one(con, "SELECT count(*) FROM question")[0] == 0:
            sys.exit("No seed data. Run `make up` then `make seed` first.")
    step_ingest()
    step_photos()
    step_analysis()
    step_memory()
    step_strategy()
    step_proof()
    h(7, "Read-only UI")
    print(f"""
  Feedback for att_8812 (Q14, 8.5 min saveable):  {URL}/attempt/att_8812
  Profile timeline for Aarav:                     {URL}/student/s_1042/profile
  GT4 strategy for Aarav (full prompt + tokens):  {URL}/student/s_1042/strategy/GT4
  System view (ledger, chart, cache):             {URL}/system
  Done in {time.time() - T0:.0f}s.""")
    if no_ui:
        return
    import uvicorn
    threading.Timer(1.5, lambda: webbrowser.open(URL + "/attempt/att_8812")).start()
    uvicorn.run("mindmap.api.app:app", port=8000, log_level="warning")


if __name__ == "__main__":
    main()
