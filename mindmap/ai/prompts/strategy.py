"""AI CALL #3 prompt + context builder. The prompt is written line by line from tables, each block with a
filter and a cap. Nothing raw goes in: no events, no rulings, no photos, no old prompts."""
from __future__ import annotations

from mindmap.ai import tokens
from mindmap.ai.schemas import RULE_IDS
from mindmap.common.settings import rules

PROMPT_VERSION = "strategy-v1"

RULE_HELP = {
    "cap_per_question": "stop a question at the per-question cap and move on",
    "defer_weak_concepts": "within each section do the weak-concept questions last",
    "mark_and_return": "mark a stuck question for review and come back if time remains",
    "start_strongest_section": "open the paper with the strongest section",
    "reserve_final_review": "keep the final 5 minutes for re-checking answers",
    "no_blind_guess": "never answer in seconds without some working",
    "use_specified_method": "use the specified method on the flagged questions",
}

SYSTEM = f"""You choose a pre-exam plan for one student. You get 3 candidate plans (P1-P3) already scored by code.
Reply with one JSON object only:
{{"chosen": "P1|P2|P3", "section_order": [3 section names, exactly the chosen plan's order],
 "time_box_min": {{section: minutes}}, "per_question_cap_min": number, "endgame": "none|review5" (same as the chosen plan),
 "rules": [at most 4 ids from the allowed list], "why": [1 to 3 short lines]}}
Rules:
- Pick the plan that best fits the student's habits and active problems; the code score is a guide, not an order.
- You may move each time box and the cap by at most {rules()['strategy']['adjust_pct']}% from the chosen plan. Boxes plus any review time must not exceed the test duration.
- Use only numbers that appear in the lines below. Each why line is one sentence of at most 25 words.
- Allowed rules:
{chr(10).join(f'  {k}: {v}' for k, v in RULE_HELP.items() if k in RULE_IDS)}"""


def plan_line(p: dict) -> str:
    order = ">".join(p["order"])
    box = "/".join(f"{p['box'][s]:g}" for s in p["order"])
    end = "review5 (last 5 min)" if p["endgame"] == "review5" else "no review"
    return (f"{p['id']} order {order} | boxes {box} min | cap {p['cap_min']} min | {end} | "
            f"expected {p['score']} marks | rules {','.join(p['rules'])}")


def build(m: dict, test: dict, ctx: dict, cands: list[dict]) -> tuple[str, str]:
    """Returns (system, user). Drops lowest-priority lines until it fits the token budget."""
    budget = rules()["tokens"]["prompt_budget"]
    steps = [(5, 5, 5, 5, False), (3, 5, 5, 5, False), (3, 4, 5, 4, False), (2, 3, 4, 3, False), (1, 3, 3, 3, False),
             (1, 2, 3, 2, True), (0, 2, 2, 2, True)]            # last two also drop strengths + work style
    for n_head, n_trend, n_prob, n_weak, lean in steps:
        user = _render(m, test, ctx, cands, n_head, n_trend, n_prob, n_weak, lean)
        if tokens.count_text(SYSTEM) + tokens.count_text(user) <= budget:
            break
    return SYSTEM, user


def _render(m, test, ctx, cands, n_head, n_trend, n_prob, n_weak, lean=False) -> str:
    L = [f"TEST {test['test_id']} ({test['kind']}, {m['duration']} min): " + ", ".join(
        f"{s} {lo}-{hi}" for s, lo, hi in ctx["layout"]) + "; +4 right, -1 wrong"]
    L.append("TRENDS (last tests, oldest first):")
    L += ctx["trends"][-n_trend:]
    L.append("BEHAVIOUR:")
    L += ctx["sections_lines"] + ctx["habits"][:4] + ([] if lean else ctx["strengths"] + ctx["style"])
    L.append(f"ACTIVE PROBLEMS (seen/{ctx['n_tests']} tests):")
    L += ctx["problems"][:n_prob] or ["none"]
    L.append("WEAK CONCEPTS (questions in this test):")
    L += ctx["weak"][:n_weak] or ["none"]
    L.append("LAST HEADLINES:")
    L += (ctx["headlines"][-n_head:] if n_head else []) or ["none"]
    L.append("CANDIDATES:")
    L += [plan_line(p) for p in cands]
    return "\n".join(L)
