"""Token ledger: one row per model call, and one zero-token row per cache hit."""
from __future__ import annotations

from mindmap.common.settings import rules


def cost_usd(model: str, mode: str, input_tokens: int, output_tokens: int) -> float:
    ai = rules()["ai"]
    p = ai["pricing"][model]
    c = (input_tokens * p["input"] + output_tokens * p["output"]) / 1_000_000
    return round(c * (ai["batch_discount"] if mode == "batch" else 1.0), 6)


def record(con, *, subject: str, test_id: str | None, prompt_type: str, model: str, mode: str,
           input_tokens: int, output_tokens: int, cache_hit: bool = False, is_retry: bool = False,
           provider: str | None = None) -> None:
    provider = provider or ("recorded" if mode == "recorded" else "claude")
    cost = 0.0 if cache_hit else cost_usd(model, mode, input_tokens, output_tokens)
    con.execute(
        """INSERT INTO token_ledger (subject, test_id, prompt_type, model, ai_mode, cache_hit, is_retry,
                                     input_tokens, output_tokens, cost_usd, provider)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (subject, test_id, prompt_type, model, mode, cache_hit, is_retry, input_tokens, output_tokens, cost, provider))
