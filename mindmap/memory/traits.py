"""Fixed, code-defined vocabularies and detection rules for the Layer 3 profile.

Traits (behaviour) and skills are NOT discovered by the AI: they are a closed list, each with a rule that
turns one test's Layer 2 summary into a 0..1 observation. That keeps the profile a fixed size and makes
every status explainable.
"""
from __future__ import annotations

from mindmap.common.settings import rules

TRAITS = {
    "overruns_hard_questions": "stays over 5 minutes on single questions",
    "late_rush": "rushes the last 10 minutes (answers in a fraction of the earlier time)",
    "fast_guessing": "gives fast wrong answers with little work",
    "second_guessing": "changes right answers to wrong",
    "unused_time": "finishes with a lot of time unused",
    "leaves_unattempted": "leaves several questions unattempted",
}
SKILLS = {
    "sign_care": "keeps signs straight through multi-step algebra",
    "method_selection": "picks the efficient method for the question",
    "calculation_accuracy": "arithmetic and algebra accuracy",
    "answer_review": "keeps correct answers instead of changing them",
    "time_management": "stays near the typical pace per section",
}
# trait/skill -> table row that an insight action attaches to (see layer3_profile.ACTION_ROW)


def clip(x: float) -> float:
    return max(0.0, min(1.0, x))


def trait_obs(summ: dict) -> dict[str, float]:
    t, b, tot = rules()["traits"], summ["behaviour"], summ["totals"]
    late = b["late"]
    rush = 0.0
    if late["n"] >= t["late_rush_min_questions"] and late["early_avg_s"] and late["avg_s"] is not None \
            and late["avg_s"] <= t["late_rush_speed_ratio"] * late["early_avg_s"]:
        rush = clip(1 - late["avg_s"] / late["early_avg_s"])
    return {
        "overruns_hard_questions": clip(b["n_over_5min"] / 4) if b["n_over_5min"] >= t["overrun_questions_min"] else 0.0,
        "late_rush": rush,
        "fast_guessing": clip(b["n_fast_wrong"] / 6) if b["n_fast_wrong"] >= t["fast_wrong_min"] else 0.0,
        "second_guessing": clip(b["n_right_to_wrong"] / 4) if b["n_right_to_wrong"] >= t["right_to_wrong_min"] else 0.0,
        "unused_time": clip(b["unused_min"] / 10) if b["unused_min"] >= t["unused_min_minutes"] else 0.0,
        "leaves_unattempted": clip(tot["skipped"] / 6) if tot["skipped"] >= t["skipped_min"] else 0.0,
    }


def skill_obs(summ: dict) -> dict[str, float]:
    t, d, tot = rules()["traits"], summ["diagnoses"], summ["totals"]
    att = max(1, tot["attempted"])
    over = sum(s["over_min"] for s in summ["sections"].values())
    return {
        "sign_care": 0.0 if d.get("sign_error", 0) else 1.0,
        "method_selection": clip(1 - 0.5 * d.get("inefficient_method", 0)),
        "calculation_accuracy": clip(1 - (d.get("calculation_error", 0) / att) / t["calc_rate_zero_at"]),
        "answer_review": clip(1 - 0.5 * d.get("changed_right_to_wrong", 0)),
        "time_management": clip(1 - over / (t["overrun_zero_at_pct"] / 100 * tot["duration_min"])),
    }
