"""Write recorded AI rulings to fixtures/ruling/. Usage: python -m seed.rulings

IMPORTANT: these are SYNTHESISED, not real model output. They are derived from the simulator's ground
truth (persona_truth.json) so the recorded pipeline is deterministic and offline. The 4 real photos
that match their stem have hand-written rulings describing what is visible in the photo. Running
AI_MODE=live (or batch) overwrites a fixture with the real model reply.
Special cases exercise the guardrails: a low-confidence retry, an invalid approach_id, an off-topic photo.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from mindmap.ai.schemas import CHECKS

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "fixtures" / "ruling"
ERR_MAP = {"none": "none", "sign_error": "sign_error", "calculation": "calculation", "concept": "concept",
           "careless": "calculation", "guess": "incomplete", "second_guessing": "none"}


def checks(rng: random.Random, tr: dict, qid: str, attempt: str) -> dict:
    et = tr["error_type"]
    c = {k: True for k in CHECKS}
    c["steps_shown"] = et != "guess"
    c["problem_restated"] = rng.random() < 0.6
    c["formula_stated"] = rng.random() < 0.8 and et != "guess"
    c["units_tracked"] = rng.random() < 0.7
    c["sign_care"] = et != "sign_error"
    c["algebra_correct"] = et not in ("calculation", "careless", "concept")
    c["final_answer_boxed"] = rng.random() < 0.5
    c["answer_matches_work"] = et != "second_guessing"
    c["diagram_used"] = rng.random() < 0.25
    c["checks_answer"] = rng.random() < (0.0 if attempt.startswith("att_89") else 0.25)
    c["organised_layout"] = rng.random() < 0.7
    c["variables_defined"] = rng.random() < 0.75
    return c


def synth(attempt: str, qid: str, tr: dict) -> dict:
    rng = random.Random(f"ruling-{attempt}-{qid}")
    guess = tr["error_type"] == "guess" or not tr["approach_id"]
    aid = tr["approach_id"] or f"{qid}_OTHER"
    et = ERR_MAP[tr["error_type"]]
    return {
        "approach_id": aid,
        "matches_specified": aid == f"{qid}_A1",
        "other_description": ("Very little work shown; answer looks guessed" if guess
                              else "Method not among the listed approaches") if aid.endswith("_OTHER") else None,
        "error_type": et,
        "error_step": tr["error_step"] if et not in ("none", "incomplete") else None,
        "checks": checks(rng, tr, qid, attempt),
        "confidence": round(rng.uniform(0.8, 0.95), 2),
    }


# Hand-written from looking at the 4 real photos that belong to their stem.
HAND = {
    ("att_9014", "Q14"): {  # photo: king's property, steps 1-3 of the reference, boxed pi/4
        "approach_id": "Q14_A1", "matches_specified": True, "other_description": None, "error_type": "none",
        "error_step": None, "confidence": 0.96,
        "checks": dict(zip(CHECKS, [True, True, True, True, True, True, True, False, True, False, False, True]))},
    ("att_8812", "Q14"): {  # photo: u = 1+x substitution on a definite integral, boxed answer
        "approach_id": "Q14_A2", "matches_specified": False, "other_description": None, "error_type": "none",
        "error_step": None, "confidence": 0.93,
        "checks": dict(zip(CHECKS, [True, True, True, True, True, True, True, True, True, False, False, True]))},
    ("att_9015", "Q19"): {  # AP: a_n = a + (n-1)d, n=18, 9th + 10th term, boxed 3
        "approach_id": "Q19_A2", "matches_specified": False, "other_description": None, "error_type": "none",
        "error_step": None, "confidence": 0.95,
        "checks": dict(zip(CHECKS, [True, True, True, True, True, True, True, True, True, False, False, True]))},
    ("att_9013", "Q11"): {  # derivative: quotient rule inside a chain rule, no box
        "approach_id": "Q11_A1", "matches_specified": True, "other_description": None, "error_type": "none",
        "error_step": None, "confidence": 0.92,
        "checks": dict(zip(CHECKS, [True, True, True, True, True, True, True, False, True, False, False, True]))},
    ("att_9012", "Q4"): {   # dense Lagrangian page: right tools, wrong result for this problem
        "approach_id": "Q4_OTHER", "matches_specified": False,
        "other_description": "Lagrangian mechanics with generalised coordinates r and theta",
        "error_type": "concept", "error_step": 1, "confidence": 0.74,
        "checks": dict(zip(CHECKS, [True, False, True, True, False, True, False, False, False, False, False, False]))},
}


def write(attempt: str, qid: str, tier: str, resp: dict, source: str) -> None:
    FX.mkdir(parents=True, exist_ok=True)
    model = "claude-haiku-5-5" if tier == "haiku" else "claude-sonnet-5-5"
    (FX / f"{attempt}__{qid}.{tier}.json").write_text(json.dumps(
        {"prompt_type": "ruling", "subject": f"{attempt}:{qid}", "model": model, "source": source, "response": resp},
        indent=1) + "\n")


def main() -> None:
    truth = json.loads((ROOT / "seed" / "out" / "truth" / "persona_truth.json").read_text())
    manifest = json.loads((ROOT / "photos" / "manifest.json").read_text())
    skip = {("att_8812", "Q22"), ("att_8812", "Q23")}              # intake edge cases are rejected, never ruled
    n = 0
    for e in manifest:
        a, q = e["attempt_id"], e["question_id"]
        if e["slot"] != 1 or (a, q) in skip or q not in truth[a]["questions"]:
            continue
        tr = truth[a]["questions"][q]
        if (a, q) in HAND:
            write(a, q, "haiku", HAND[(a, q)], "hand-written from the real photo")
        else:
            write(a, q, "haiku", synth(a, q, tr), "synthesised from simulator ground truth")
        n += 1

    # --- guardrail cases -------------------------------------------------------------------------
    # 1) Haiku invents an approach_id that is not in the list -> rejected -> Sonnet answers correctly.
    bad = synth("att_8812", "Q15", truth["att_8812"]["questions"]["Q15"])
    write("att_8812", "Q15", "haiku", {**bad, "approach_id": "Q15_A9"}, "synthesised: INVALID approach_id on purpose")
    write("att_8812", "Q15", "sonnet", bad, "synthesised from simulator ground truth")
    # 2) Haiku unsure (0.58) about a sign-error page -> Sonnet is sure (0.91) and names the sign error.
    tr = truth["att_8813"]["questions"]["Q17"]
    good = synth("att_8813", "Q17", tr)
    write("att_8813", "Q17", "haiku", {**good, "error_type": "calculation", "confidence": 0.58},
          "synthesised: LOW CONFIDENCE on purpose")
    write("att_8813", "Q17", "sonnet", {**good, "confidence": 0.91}, "synthesised from simulator ground truth")
    # 3) Off-topic real photo ('2+2=5'): both models stay unsure -> the guardrail drops the AI part.
    off = {"approach_id": "Q20_OTHER", "matches_specified": False,
           "other_description": "Algebraic 'proof' that 2+2=5; unrelated to the quadratic-equations question",
           "error_type": "off_topic", "error_step": None, "confidence": 0.3,
           "checks": dict(zip(CHECKS, [True, False, False, False, False, False, False, True, False, False, False, False]))}
    write("att_8912", "Q20", "haiku", off, "hand-written from the real off-topic photo")
    write("att_8912", "Q20", "sonnet", {**off, "confidence": 0.36}, "hand-written from the real off-topic photo")
    # 4) The model reports a concept error on an answer the exam log says is CORRECT -> the guardrail ignores it.
    ok = synth("att_8813", "Q18", truth["att_8813"]["questions"]["Q18"])
    write("att_8813", "Q18", "haiku", {**ok, "error_type": "concept", "error_step": 1, "confidence": 0.88},
          "synthesised: CONTRADICTS the facts on purpose (answer is correct)")
    print(f"fixtures/ruling: {len(list(FX.glob('*.json')))} files (haiku + 3 sonnet retries)")


if __name__ == "__main__":
    main()
