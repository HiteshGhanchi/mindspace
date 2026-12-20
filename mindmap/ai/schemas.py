"""Pydantic output schemas for the AI calls. Everything the model returns is validated here."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

CHECKS = [  # 12 work-quality checks; True = good practice present (n/a counts as True)
    "steps_shown", "problem_restated", "formula_stated", "variables_defined", "units_tracked",
    "sign_care", "algebra_correct", "final_answer_boxed", "answer_matches_work", "diagram_used",
    "checks_answer", "organised_layout",
]
ERROR_TYPES = ["none", "sign_error", "calculation", "concept", "incomplete", "unreadable", "off_topic"]


class Ruling(BaseModel):
    approach_id: str
    matches_specified: bool
    other_description: str | None = None
    error_type: Literal["none", "sign_error", "calculation", "concept", "incomplete", "unreadable", "off_topic"]
    error_step: int | None = Field(default=None, ge=1)
    checks: dict[str, bool]
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("checks")
    @classmethod
    def _all_checks(cls, v):
        if set(v) != set(CHECKS):
            raise ValueError(f"checks must be exactly {CHECKS}")
        return v


def parse_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply (tolerates code fences / a preamble)."""
    import json
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start:end + 1])


def validate_ruling(raw: dict, allowed_ids: list[str], specified_id: str) -> Ruling:
    """Schema + business rules. The approach_id MUST be one of the question's listed IDs."""
    r = Ruling.model_validate(raw)
    if r.approach_id not in allowed_ids:
        raise ValueError(f"approach_id {r.approach_id!r} is not in {allowed_ids}")
    if r.matches_specified != (r.approach_id == specified_id):
        raise ValueError("matches_specified disagrees with approach_id")
    if r.approach_id.endswith("_OTHER") and not (r.other_description or "").strip():
        raise ValueError("approach OTHER needs other_description")
    if r.error_type == "none" and r.error_step is not None:
        raise ValueError("error_step must be null when error_type is none")
    return r


# ---- AI CALL #2: test insight --------------------------------------------------------------------
ACTION_IDS = ["practice_method", "timebox", "recheck_signs", "start_strongest", "final_review",
              "no_blind_guess", "keep_first_answer", "drill_concept"]
FINDING_TYPES = ["method", "time_sink", "concept_gap", "pacing", "habit", "careless", "strength"]


class Finding(BaseModel):
    type: Literal["method", "time_sink", "concept_gap", "pacing", "habit", "careless", "strength"]
    target: str
    evidence: list[str] = Field(min_length=1)       # line ids from the prompt (S1, M2, SEC1, B1 ...)
    impact_min: float = Field(ge=0)
    confidence: float = Field(ge=0.0, le=1.0)
    text: str


class Action(BaseModel):
    action_id: str
    target: str

    @field_validator("action_id")
    @classmethod
    def _allowed(cls, v):
        if v not in ACTION_IDS:
            raise ValueError(f"action_id {v!r} not in the allowed list")
        return v


class Insight(BaseModel):
    headline: str
    findings: list[Finding] = Field(min_length=1, max_length=5)
    actions: list[Action] = Field(min_length=1, max_length=3)


# ---- AI CALL #3: pre-exam strategy ------------------------------------------------------------------
RULE_IDS = ["cap_per_question", "defer_weak_concepts", "mark_and_return", "start_strongest_section",
            "reserve_final_review", "no_blind_guess", "use_specified_method"]


class StrategyChoice(BaseModel):
    chosen: str
    section_order: list[str]
    time_box_min: dict[str, float]
    per_question_cap_min: float
    endgame: Literal["none", "review5"]
    rules: list[str] = Field(max_length=4)
    why: list[str] = Field(min_length=1, max_length=3)
