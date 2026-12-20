"""AI CALL #1 prompt: judge ONE question's rough work. Nothing else goes in: no raw events, no other
questions, no history. The photo(s) travel as image blocks next to this text."""
from __future__ import annotations

from mindmap.ai.schemas import CHECKS, ERROR_TYPES

PROMPT_VERSION = "ruling-v1"

SYSTEM = f"""You grade a student's handwritten rough work for ONE exam question and answer with a single JSON object, nothing else.

Fields:
- approach_id: the ID of the method the student actually used. It MUST be one of the listed IDs. Use the OTHER id if none fits.
- matches_specified: true only if approach_id is the one marked SPECIFIED.
- other_description: one short sentence describing the method, required when approach_id is the OTHER id, else null.
- error_type: one of {', '.join(ERROR_TYPES)}. "none" if the work is right.
- error_step: 1-based step number of the student's work where the first error occurs, null if none.
- checks: an object with exactly these boolean keys (true = good practice present, not applicable = true): {CHECKS}.
- confidence: 0 to 1, how sure you are given legibility and whether the work belongs to this question.

If the photo is unreadable use error_type "unreadable"; if it is unrelated to the question use "off_topic", the OTHER id, and confidence 0.4 or lower.
The facts below come from the exam log and are reliable; do not contradict them. Judge the work, not the person."""


def build_user_text(q: dict) -> str:
    """q: question dict + facts. Keys: question_id, section, concept, difficulty, stem, answer_key,
    student_answer, status, labels, time_ratio, speed_bucket, approaches[{approach_id,label,is_specified,reference_steps}],
    n_photos."""
    lines = [f"QUESTION {q['question_id']} ({q['section']}, {q['concept']}, difficulty {q['difficulty']}/5)",
             q["stem"], f"ANSWER KEY: {q['answer_key']}",
             f"STUDENT FINAL ANSWER: {q['student_answer'] or 'none'} ({q['status']})", "APPROACHES:"]
    for a in q["approaches"]:
        tag = " [SPECIFIED]" if a["is_specified"] else ""
        lines.append(f"- {a['approach_id']}{tag}: {a['label']}")
        for i, step in enumerate(a["reference_steps"], 1):
            lines.append(f"    step {i}: {step}")
    flags = ", ".join(q["labels"]) or "none"
    ratio = f", {q['time_ratio']}x class median time ({q['speed_bucket']})" if q["time_ratio"] else ""
    lines.append(f"TRIAGE FLAGS: {flags}{ratio}")
    lines.append(f"PHOTOS ATTACHED: {q['n_photos']}")
    return "\n".join(lines)
