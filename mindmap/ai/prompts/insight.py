"""AI CALL #2 prompt: turn ONE test's compact summary lines into a headline, findings and <=3 actions.
The model sees summary lines with ids (S1, M2, SEC1, B1) and the previous headline only; it never sees
events, photos, rulings or older tests. Every number and ref it returns is re-checked by code."""
from __future__ import annotations

from mindmap.ai.schemas import ACTION_IDS, FINDING_TYPES

PROMPT_VERSION = "insight-v1"

ACTION_HELP = {
    "practice_method": "practise the specified method on the target concept",
    "timebox": "hard time cap on the target section, then move on",
    "recheck_signs": "re-check signs at every step of the target concept",
    "start_strongest": "begin with the target (strongest) section",
    "final_review": "keep the last minutes for re-checking answers",
    "no_blind_guess": "never answer in seconds; show some working",
    "keep_first_answer": "change an answer only with written proof",
    "drill_concept": "focused problem set on the target concept",
}

SYSTEM = f"""You write post-test feedback for one student from the summary lines below. Reply with one JSON object only.

{{"headline": str (at most 20 words), "findings": [{{"type", "target", "evidence", "impact_min", "confidence", "text"}}] (1-4),
 "actions": [{{"action_id", "target"}}] (1-3, most important first)}}

Rules:
- type is one of {', '.join(FINDING_TYPES)}. text is one short sentence for the student.
- evidence: the line ids you rely on (for example S1, M2, SEC1, B1). Use only ids that appear below.
- impact_min: the sum of the [cost] values of the evidence lines you cite (0 for strengths and habits). Never invent or round up.
- target: a question id, concept, section name or the test id that appears in the lines.
- Use only numbers that appear in the lines. Do not mention a question that is not listed.
- action_id must be one of:
{chr(10).join(f'  {k}: {v}' for k, v in ACTION_HELP.items() if k in ACTION_IDS)}
- Be specific and kind. Do not repeat the PREVIOUS HEADLINE; say what changed."""
