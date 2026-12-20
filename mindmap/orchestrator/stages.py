"""Stage registry = the workflow definition (plays an Argo Workflow YAML).

kind 'fan_out': one job per bundle of attempts, run in parallel.   kind 'single': one job for the test.
Every stage lists `needs`: the stage that must be fully complete first (a barrier).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from mindmap.analysis import s1_facts, s2_class_stats, s3_triage, s4_ruling, s5_approach, s6_cards


@dataclass(frozen=True)
class Stage:
    name: str
    kind: str                       # fan_out | single
    fn: Callable
    needs: str | None = None
    note: str = ""


STAGES = [
    Stage("s1_facts", "fan_out", s1_facts.run_bundle, None, "facts + correctness per question"),
    Stage("s2_class_stats", "single", s2_class_stats.run, "s1_facts", "BARRIER: class medians need every S1 bundle"),
    Stage("s3_triage", "fan_out", s3_triage.run_bundle, "s2_class_stats", "labels + pick questions for the AI"),
    Stage("s4_ruling", "fan_out", s4_ruling.run_bundle, "s3_triage", "AI CALL #1: ruling on rough work (+Sonnet retry)"),
    Stage("s5_approach", "single", s5_approach.run, "s4_ruling", "BARRIER: median time per approach (>=10 correct solvers)"),
    Stage("s6_cards", "fan_out", s6_cards.run_bundle, "s5_approach", "question cards: diagnosis + guardrails + minutes_saveable"),
]
BY_NAME = {s.name: s for s in STAGES}
