"""Pre-exam strategy runner (AI CALL #3). One plan per student for an upcoming test.

  python -m mindmap.strategy.run GT4 [--force]

prepare()  tables -> planner -> prompt          (no AI)
run()      cache -> Haiku -> validate -> Sonnet -> template fallback -> strategy_plan
"""
from __future__ import annotations

import argparse

from psycopg.types.json import Jsonb

from mindmap.ai import cache, ledger, tokens
from mindmap.ai.client import AIRequest, get_client
from mindmap.ai.prompts import strategy as P
from mindmap.ai.schemas import StrategyChoice, parse_json
from mindmap.common import db
from mindmap.common.logging import get_logger
from mindmap.common.settings import rules, settings
from mindmap.strategy import context, planner, validator

log = get_logger("strategy")


def prepare(con, sid: str, test_id: str) -> dict:
    kind = con.execute("SELECT kind FROM test WHERE test_id=%s", (test_id,)).fetchone()[0]
    m, raw = context.load_model(con, sid, test_id)
    cands = planner.candidates(m)
    ctx = context.load_context(con, sid, test_id, m, raw)
    system, user = P.build(m, {"test_id": test_id, "kind": kind}, ctx, cands)
    return {"model": m, "cands": cands, "ctx": ctx, "system": system, "user": user, "sections": list(m["sections"])}


def template_why(prep: dict) -> list[str]:
    """Deterministic explanation, built only from numbers that are in the prompt."""
    p, m = prep["cands"][0], prep["model"]
    first = p["order"][0]
    lines = [f"{first} first: {round(100 * m['sections'][first]['acc'])}% accuracy there, "
             f"expected {p['score']} marks with this plan."]
    if prep["ctx"]["problems"]:
        lines.append(f"Cap questions at {p['cap_min']} min because " + prep["ctx"]["problems"][0][2:].split(" (")[0].replace("_", " ")
                     + " keeps recurring.")
    if p["endgame"] == "review5":
        lines.append("Keep the last 5 min for review to protect late answers.")
    return lines


def run(test_id: str, force: bool = False, client=None, students: list[str] | None = None) -> list[dict]:
    ai = rules()["ai"]
    client, version = client or get_client(), ai["prompt_versions"]["strategy"]
    main_model, retry_model = settings().ai_model_main, settings().ai_model_retry
    results = []
    with db.connect() as con:
        for (sid,) in con.execute("SELECT student_id FROM student WHERE NOT is_background AND student_id IN (SELECT student_id FROM profile_snapshot) ORDER BY 1").fetchall():
            if students is not None and sid not in students:
                continue
            prep = prepare(con, sid, test_id)
            system, user, cands = prep["system"], prep["user"], prep["cands"]
            n_tok = tokens.count_text(system) + tokens.count_text(user)
            subject, ihash = f"{sid}:{test_id}", cache.input_hash(version, main_model, system, user)
            hit = None if force else cache.get(con, subject, "strategy", ihash, version)
            if hit:
                ledger.record(con, subject=subject, test_id=test_id, prompt_type="strategy", model=hit["source_model"],
                              mode=client.mode, input_tokens=0, output_tokens=0, cache_hit=True)
                out = hit
            else:
                out = None
                for model, tier in ((main_model, "haiku"), (retry_model, "sonnet")):
                    req = AIRequest("strategy", subject, model, system, user, [], ai["max_output_tokens"])
                    resp = client.complete_many([req])[req.custom_id]
                    if isinstance(resp, Exception):
                        checks = [{"check": "call", "ok": False, "detail": str(resp)}]
                        ch = None
                    else:
                        ledger.record(con, subject=subject, test_id=test_id, prompt_type="strategy", model=model,
                                      mode=resp.mode, provider=resp.provider, input_tokens=resp.input_tokens, output_tokens=resp.output_tokens,
                                      is_retry=tier == "sonnet")
                        try:
                            ch = StrategyChoice.model_validate(parse_json(resp.text))
                            checks = [{"check": "schema valid", "ok": True, "detail": ""}] + validator.validate(
                                ch, cands, prep["model"]["duration"], prep["sections"], system + "\n" + user)
                        except Exception as exc:
                            ch, checks = None, [{"check": "schema", "ok": False, "detail": str(exc).splitlines()[0][:120]}]
                    if ch is not None and all(c["ok"] for c in checks):
                        out = {"choice": ch.model_dump(), "checks": checks, "source": tier, "source_model": model}
                        break
                    log.info("strategy %s failed validation on %s: %s", sid, tier,
                             "; ".join(f"{c['check']} ({c['detail']})" for c in checks if not c["ok"]))
                if out is None:
                    ch = validator.template_choice(cands, template_why(prep))
                    checks = [{"check": "schema valid", "ok": True, "detail": ""}] + validator.validate(
                        ch, cands, prep["model"]["duration"], prep["sections"], system + "\n" + user)
                    out = {"choice": ch.model_dump(), "checks": checks, "source": "template", "source_model": "template"}
                if out["source"] != "template":        # never cache a fallback: a transient AI failure must not become permanent
                    cache.put(con, subject, "strategy", ihash, version, out, out["source_model"])
            con.execute(
                """INSERT INTO strategy_plan (student_id, test_id, candidates, chosen, why, prompt_text, prompt_tokens,
                       validation, used_fallback, source, model_view)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (student_id, test_id) DO UPDATE SET
                   candidates=EXCLUDED.candidates, chosen=EXCLUDED.chosen, why=EXCLUDED.why, prompt_text=EXCLUDED.prompt_text,
                   prompt_tokens=EXCLUDED.prompt_tokens, validation=EXCLUDED.validation,
                   used_fallback=EXCLUDED.used_fallback, source=EXCLUDED.source, model_view=EXCLUDED.model_view,
                   followed=NULL, followed_detail=NULL""",
                (sid, test_id, Jsonb(cands), Jsonb(out["choice"]), "\n".join(out["choice"]["why"]),
                 system + "\n---\n" + user, n_tok, Jsonb(out["checks"]), out["source"] == "template", out["source"],
                 Jsonb({"sections": prep["model"]["sections"], "traits": prep["model"]["traits"]})))
            results.append({"student": sid, "source": out["source"]})
        con.commit()
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("test", nargs="?", default="GT4")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    print(run(a.test, a.force))
