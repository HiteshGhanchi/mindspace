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
