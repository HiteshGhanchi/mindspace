"""Planner (code): enumerate 6 section orders x time-box options x per-question cap x endgame rule,
score each with scorer.score_plan, keep the top 3 as P1..P3."""
from __future__ import annotations

import math
from itertools import permutations

from mindmap.common.settings import rules
from mindmap.strategy.scorer import score_plan


def boxes(m: dict, order: tuple, kind: str, budget: float, cap_min: int) -> dict[str, float]:
    secs = list(order)
    # plan on a sane pace: a rusher is planned at >= 0.6x class time, an overrunner is trimmed to <= 1.6x
    need = {s: m["sections"][s]["typical_min"] * min(max(m["sections"][s]["speed"], 0.6), 1.6) for s in secs}
    if kind == "even":
        w = {s: 1.0 for s in secs}
    elif kind == "proportional":
        w = {s: max(need[s], 0.5) for s in secs}
    else:                                                # strong_heavy: more minutes where marks come easier
        w = {s: max(need[s], 0.5) * max(m["sections"][s]["acc"], 0.05) ** 2 for s in secs}
    tot = sum(w.values())
    return {s: math.floor(budget * w[s] / tot * 2) / 2 for s in secs}   # half-minute grid, floored so the sum never exceeds the budget


def default_rules(m: dict, plan: dict) -> list[str]:
    out = ["cap_per_question"]
    if plan["endgame"] == "review5":
        out.append("reserve_final_review")
    if m["weak_concepts"]:
        out.append("defer_weak_concepts")
    if plan["order"][0] == max(m["sections"], key=lambda s: m["sections"][s]["acc"]):
        out.append("start_strongest_section")
    return out[:rules()["strategy"]["max_rules"]]


def candidates(m: dict) -> list[dict]:
    if not m["sections"]:
        raise ValueError("the student has no profile yet: nothing to plan from")
    c = rules()["strategy"]
    allp = []
    for order in permutations(m["sections"]):
        for kind in c["timebox_options"]:
            for cap in c["cap_options_min"]:
                for end in ("none", "review5"):
                    budget = m["duration"] - (c["review_min"] if end == "review5" else 0)
                    plan = {"order": list(order), "timebox": kind, "cap_min": cap, "endgame": end,
                            "box": boxes(m, order, kind, budget, cap)}
                    plan["score"], plan["parts"] = score_plan(m, plan)
                    allp.append(plan)
    # best first; on equal scores prefer the looser cap, then no review (fewer constraints for the student)
    allp.sort(key=lambda p: (-p["score"], -p["cap_min"], p["endgame"] != "none", p["order"], p["timebox"]))
    top, seen = [], set()
    for p in allp:                                       # keep 3 genuinely different plans
        sig = (tuple(p["order"]), tuple(p["box"].values()), p["endgame"])
        if sig not in seen:
            seen.add(sig)
            top.append(p)
        if len(top) == c["keep_top"]:
            break
    for i, p in enumerate(top, 1):
        p["id"] = f"P{i}"
        p["rules"] = default_rules(m, p)
    return top
