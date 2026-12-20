"""M4 live check:  ENV=cloud AWS_PROFILE=mindmap AI_PROVIDER=claude AI_MODE=live python -m scripts.ai_check [attempt question]
(default att_9014 Q14, the king's-property photo; also att_8812 Q14)

One real Claude ruling on the att_8812 Q14 photo (Haiku 5.5, Sonnet 5.5 retry if unsure), with real token usage and cost
written to the ledger, then the budget guard forced over its limit to show the switch to recorded replies.
Replies are saved under fixtures/raw/ (git-ignored), never over the committed fixtures.
"""
from __future__ import annotations

import json
import os

from mindmap.ai import budget, ledger, tokens
from mindmap.ai.client import AIRequest, LiveClient, get_client, provider_name
from mindmap.ai.schemas import parse_json
from mindmap.analysis import s4_ruling
from mindmap.common import db
from mindmap.common.settings import ROOT, rules, settings

import sys

# Facts per known case, exactly as the local pipeline computed them (S1/S3), because the cloud database has no analysis tables until M5.
CASES = {
    ("att_8812", "Q14"): dict(test="GT1", status="correct", answer="B", labels=["slow_correct"], ratio=2.3, bucket="slow",
                              note="Aarav, substitution; photo shows a DIFFERENT integral, so a live model says off_topic"),
    ("att_9014", "Q14"): dict(test="HW1", status="correct", answer="A", labels=[], ratio=1.04, bucket="normal",
                              note="Kabir, king's property; photo matches the question, a live model should say Q14_A1"),
}
ATT, Q = sys.argv[1:3] if len(sys.argv) >= 3 else ("att_9014", "Q14")
CASE = CASES[(ATT, Q)]


def build(con, model):
    """The same prompt the S4 stage builds. Cloud Neon has no analysis tables yet (M5), so the S1/S3 facts for att_8812 Q14
    are stated here exactly as the local pipeline computed them (686 s, answer B correct, 2.3x the class median)."""
    sec, concept, diff, stem, key = con.execute("SELECT section, concept, difficulty, stem, answer_key FROM question WHERE test_id=%s AND question_id=%s", (CASE["test"], Q)).fetchone()
    appr = [dict(zip(["approach_id", "label", "is_specified", "reference_steps"], r)) for r in con.execute(
        "SELECT approach_id, label, is_specified, reference_steps FROM approach WHERE test_id=%s AND question_id=%s "
        "ORDER BY (approach_id LIKE '%%OTHER'), approach_id", (CASE["test"], Q))]
    keys = [r[0] for r in con.execute("SELECT s3_key FROM rough_work_ref WHERE attempt_id=%s AND question_id=%s AND status='accepted' AND quality='good' ORDER BY slot", (ATT, Q))]
    item = {"question_id": Q, "section": sec, "concept": concept, "difficulty": diff, "stem": stem, "answer_key": key, "student_answer": CASE["answer"],
            "status": CASE["status"], "labels": CASE["labels"], "time_ratio": CASE["ratio"], "speed_bucket": CASE["bucket"], "approaches": appr,
            "photo_keys": keys, "n_photos": len(keys)}
    system, user = s4_ruling.prompt_for(item)
    return item, AIRequest("ruling", f"{ATT}:{Q}", model, system, user, s4_ruling.fetch_images(item), rules()["ai"]["max_output_tokens"])


def show(resp, req, label):
    est = req.est_input_tokens()
    cost = ledger.cost_usd(resp.model, resp.mode, resp.input_tokens, resp.output_tokens)
    print(f"   [{label}] provider={resp.provider} model={resp.model} mode={resp.mode}")
    print(f"   input tokens: real {resp.input_tokens} vs my estimate {est} | output tokens {resp.output_tokens} | cost ${cost:.6f}")
    return cost


def main() -> None:
    s = settings()
    print(f"case: {ATT} {Q}: {CASE['note']}")
    print(f"ENV={s.env}  AI_PROVIDER={provider_name()}  daily budget ${budget.daily_budget()}  spent today ${budget.spent_today():.4f}")
    assert os.environ.get("ANTHROPIC_API_KEY"), "ANTHROPIC_API_KEY not loaded (is /mindmap/anthropic-api-key set in SSM?)"
    raw = ROOT / "fixtures" / "raw"
    live = budget.BudgetedClient(LiveClient(fixtures_root=raw))
    with db.connect() as con:
        item, req = build(con, s.ai_model_main)
        print(f"\n1. Claude Haiku on {ATT} {Q}: {len(req.images)} photo(s), {req.est_input_tokens()} estimated prompt tokens")
        resp = live.complete_many([req])[req.custom_id]
        if isinstance(resp, Exception):
            raise SystemExit(f"call failed: {resp}")
        ledger.record(con, subject=req.subject, test_id=CASE["test"], prompt_type="ruling", model=resp.model, mode=resp.mode,
                      provider=resp.provider, input_tokens=resp.input_tokens, output_tokens=resp.output_tokens)
        total = show(resp, req, "haiku")
        ruling, why = s4_ruling._try(item, resp)
        print("   reply:", json.dumps(parse_json(resp.text))[:700])
        print("   validation:", "passed" if ruling else f"FAILED ({why})", "| confidence", ruling.confidence if ruling else "-")
        if ruling is None or ruling.confidence < rules()["ai"]["ruling_min_confidence"]:
            print(f"\n2. unsure or invalid -> retry on Sonnet ({why or 'confidence below 0.7'})")
            _, req2 = build(con, s.ai_model_retry)
            r2 = live.complete_many([req2])[req2.custom_id]
            ledger.record(con, subject=req2.subject, test_id=CASE["test"], prompt_type="ruling", model=r2.model, mode=r2.mode, provider=r2.provider,
                          input_tokens=r2.input_tokens, output_tokens=r2.output_tokens, is_retry=True)
            total += show(r2, req2, "sonnet")
            rl2, why2 = s4_ruling._try(item, r2)
            print("   reply:", json.dumps(parse_json(r2.text))[:700])
            print("   validation:", "passed" if rl2 else f"FAILED ({why2})", "| confidence", rl2.confidence if rl2 else "-")
        con.commit()
        print(f"\n   total spend for this ruling: ${total:.6f}")

        print("\n3. Budget guard: pretend today's budget is already used (AI_DAILY_BUDGET_USD=0.000001) and ask again")
        os.environ["AI_DAILY_BUDGET_USD"] = "0.000001"
        g = live.complete_many([req])[req.custom_id]
        if isinstance(g, Exception):
            print("   no recorded fixture for this request, so the pipeline would use its template:", type(g).__name__)
        else:
            print(f"   provider={g.provider} mode={g.mode} notice={g.notice!r}")
            print("   reply (from fixtures/ruling, hand-written for the real photo):", json.dumps(parse_json(g.text))[:160])
        del os.environ["AI_DAILY_BUDGET_USD"]
        print("\n4. Ledger (last rows, Neon):")
        for r in con.execute("SELECT provider, ai_mode, model, input_tokens, output_tokens, cost_usd FROM token_ledger ORDER BY id DESC LIMIT 3"):
            print("  ", r)
        print("   spent today (claude):", f"${budget.spent_today():.6f}", "of", f"${budget.daily_budget()}")


if __name__ == "__main__":
    main()
