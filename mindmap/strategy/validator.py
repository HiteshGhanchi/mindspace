"""Validate the model's plan against the candidate it chose. Any failed check => Sonnet retry => template."""
from __future__ import annotations

import re

from mindmap.ai.schemas import RULE_IDS, StrategyChoice
from mindmap.common.settings import rules

NUM = re.compile(r"\d+(?:\.\d+)?")


def _norm(x: str) -> str:
    return str(float(x)).rstrip("0").rstrip(".")


def validate(ch: StrategyChoice, cands: list[dict], duration: int, sections: list[str], prompt: str) -> list[dict]:
    out = []

    def add(name, ok, detail=""):
        out.append({"check": name, "ok": bool(ok), "detail": detail})

    pct = rules()["strategy"]["adjust_pct"] / 100
    plan = next((p for p in cands if p["id"] == ch.chosen), None)
    add("chosen plan is one of the candidates", plan is not None, ch.chosen)
    if plan is None:
        return out
    add("section_order is a permutation of the sections", sorted(ch.section_order) == sorted(sections), str(ch.section_order))
    add("section_order is the chosen plan's order", ch.section_order == plan["order"])
    add("endgame matches the chosen plan", ch.endgame == plan["endgame"])
    review = rules()["strategy"]["review_min"] if ch.endgame == "review5" else 0
    total = sum(ch.time_box_min.values())
    add("boxes + review <= test duration", total + review <= duration + 1e-6, f"{total:g} + {review} vs {duration}")
    bad = {s: v for s, v in ch.time_box_min.items()
           if s not in plan["box"] or abs(v - plan["box"][s]) > pct * plan["box"][s] + 1e-6}
    add(f"each box within {int(pct * 100)}% of the plan", not bad and set(ch.time_box_min) == set(plan["box"]),
        f"outside: {bad}" if bad else "")
    add(f"cap within {int(pct * 100)}% of the plan", abs(ch.per_question_cap_min - plan["cap_min"]) <= pct * plan["cap_min"] + 1e-6,
        f"{ch.per_question_cap_min} vs {plan['cap_min']}")
    badr = [r for r in ch.rules if r not in RULE_IDS]
    add("rules come from the allowed list", not badr, f"not allowed: {badr}" if badr else "")
    words = max((len(w.split()) for w in ch.why), default=0)
    add("why lines are short", words <= 25, f"longest {words} words")
    allowed = {_norm(n) for n in NUM.findall(prompt)} | {_norm(n) for n in NUM.findall(
        " ".join(map(str, ch.time_box_min.values())) + f" {ch.per_question_cap_min}")}
    extra = sorted({_norm(n) for n in NUM.findall(" ".join(ch.why))} - allowed)
    add("numbers in why appear in the prompt or the plan", not extra, f"not found: {extra}" if extra else "")
    return out


def template_choice(cands: list[dict], why: list[str]) -> StrategyChoice:
    p = cands[0]
    return StrategyChoice(chosen=p["id"], section_order=p["order"], time_box_min=dict(p["box"]),
                          per_question_cap_min=p["cap_min"], endgame=p["endgame"], rules=p["rules"], why=why[:3])
