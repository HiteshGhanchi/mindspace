"""Budget guard around the live Claude client. Every request goes through here.

  1. today's live spend (token_ledger, provider='claude', UTC day) + a conservative estimate for this call must stay under
     ai.daily_budget_usd (env AI_DAILY_BUDGET_USD overrides) -> otherwise the request is answered from recorded fixtures;
  2. if Claude itself refuses or fails (spend cap hit, rate limit, outage) the request is answered from recorded fixtures too.
Either way the reply carries a notice the UI shows; nothing here can raise a bill beyond the budget (plus one call's estimate).
"""
from __future__ import annotations

import os

from mindmap.ai.client import AIRequest, AIResponse, RecordedClient
from mindmap.ai.ledger import cost_usd
from mindmap.common import db
from mindmap.common.logging import get_logger
from mindmap.common.settings import rules

log = get_logger("ai_budget")
NOTICE_BUDGET = "Live AI budget for today is used; showing recorded results."
NOTICE_ERROR = "Live AI is unavailable right now; showing recorded results."
EST_OUTPUT_TOKENS = 600          # conservative: our JSON replies are 250-500 tokens


def daily_budget() -> float:
    return float(os.getenv("AI_DAILY_BUDGET_USD") or rules()["ai"]["daily_budget_usd"])


def spent_today() -> float:
    with db.connect() as con:
        v = con.execute("SELECT coalesce(sum(cost_usd), 0) FROM token_ledger WHERE provider='claude' AND NOT cache_hit "
                        "AND ts >= date_trunc('day', now() at time zone 'utc') at time zone 'utc'").fetchone()[0]
    return float(v)


def status() -> dict:
    spent, cap = spent_today(), daily_budget()
    return {"spent_today_usd": round(spent, 4), "daily_budget_usd": cap, "remaining_usd": round(max(0.0, cap - spent), 4),
            "live": spent < cap, "notice": None if spent < cap else NOTICE_BUDGET}


def estimate(req: AIRequest, mode: str) -> float:
    return cost_usd(req.model, mode, req.est_input_tokens(), EST_OUTPUT_TOKENS)


class BudgetedClient:
    def __init__(self, live, recorded=None):
        self.live, self.recorded = live, recorded or RecordedClient()
        self.mode = live.mode

    def _fallback(self, reqs: list[AIRequest], notice: str) -> dict:
        out = self.recorded.complete_many(reqs)
        for v in out.values():
            if isinstance(v, AIResponse):
                v.notice = notice
        return out

    def complete_many(self, reqs: list[AIRequest]) -> dict:
        if not reqs:
            return {}
        out: dict = {}
        spent, cap = spent_today(), daily_budget()
        if self.mode == "batch":                                   # one submission: all or nothing
            if spent + sum(estimate(r, "batch") for r in reqs) > cap:
                log.info("budget: %.4f spent of %.2f, batch of %d served from recorded", spent, cap, len(reqs))
                return self._fallback(reqs, NOTICE_BUDGET)
            try:
                return self.live.complete_many(reqs)
            except Exception as exc:                               # noqa: BLE001
                log.error("claude batch failed (%s); recorded fallback", exc)
                return self._fallback(reqs, NOTICE_ERROR)
        for r in reqs:                                             # live: decide per call, spend counted as we go
            if spent + estimate(r, "live") > cap:
                out.update(self._fallback([r], NOTICE_BUDGET))
                continue
            res = self.live.complete_many([r])[r.custom_id]
            if isinstance(res, Exception):
                log.error("claude call failed (%s: %s); recorded fallback", type(res).__name__, str(res)[:160])
                out.update(self._fallback([r], NOTICE_ERROR))
                continue
            spent += cost_usd(res.model, "live", res.input_tokens, res.output_tokens)
            out[r.custom_id] = res
        return out
