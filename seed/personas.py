"""Behaviour parameters for the 3 personas and the ~200 background class students."""
from __future__ import annotations

import random

PERSONAS = {
    "s_1042": {"name": "Aarav", "persona": "Maths-first overrunner"},
    "s_2077": {"name": "Diya", "persona": "careless fast"},
    "s_3110": {"name": "Kabir", "persona": "improver"},
}

# attempt ids; att_8812 is the narrated example (s_1042, GT1, Q14)
PERSONA_ATTEMPTS = {
    "s_1042": {"GT1": "att_8812", "GT2": "att_8813", "HW1": "att_8814", "GT3": "att_8815"},
    "s_2077": {"GT1": "att_8912", "GT2": "att_8913", "HW1": "att_8914", "GT3": "att_8915"},
    "s_3110": {"GT1": "att_9012", "GT2": "att_9013", "HW1": "att_9014", "GT3": "att_9015"},
}

N_CLASS = 200
NATURAL = ["Physics", "Maths", "Chemistry"]

# seconds the s_1042 spends on Q14 beyond the class median for king's property (substitution route)
Q14_EXCESS_S = {"GT1": 510, "GT2": 480, "HW1": 450, "GT3": 540}   # GT1: 510s = 8.5 min

# s_3110: how strongly the weakness shows up per test (1 = full, 0 = fixed)
IMPROVER_W = {"GT1": 1.0, "GT2": 0.25, "HW1": 0.1, "GT3": 0.0}


def _base() -> dict:
    return {
        "section_order": NATURAL, "acc": {"Physics": 0.6, "Maths": 0.6, "Chemistry": 0.6},
        "speed": 1.0, "guess_prob": 0.04, "r2w": 0.03, "w2r": 0.03, "skip_prob": 0.12,
        "revisit_prob": 0.7, "mark_prob": 0.08, "stick_prob": 0.0, "stick_mult": 1.0,
        "abandon_prob": 0.0, "rush": False, "ibp_sign_error": 0.0, "weak": {},
        "force_approach": {}, "error_mix": {"concept": 0.5, "calculation": 0.5},
    }


def class_params(student_id: str) -> dict:
    """Stable per-student ability; same student keeps the same ability across tests."""
    r = random.Random(f"class-{student_id}")
    a = r.gauss(0, 1)
    p = _base()
    p["acc"] = {s: min(0.92, max(0.2, 0.55 + 0.14 * a + r.gauss(0, 0.05))) for s in NATURAL}
    p["speed"] = r.lognormvariate(0, 0.18)
    return p


def persona_params(student_id: str, test_id: str) -> dict:
    p = _base()
    if student_id == "s_1042":
        p.update({
            "section_order": ["Maths", "Physics", "Chemistry"],
            "acc": {"Physics": 0.6, "Maths": 0.66, "Chemistry": 0.55},
            "speed": 1.1, "stick_prob": 0.75, "stick_mult": 2.6, "abandon_prob": 0.25,
            "rush": True, "ibp_sign_error": 1.0, "skip_prob": 0.05, "revisit_prob": 0.3,
            "r2w": 0.0, "w2r": 0.0,
            "force_approach": {"integration_by_parts": "A1"},
            "error_mix": {"concept": 0.4, "calculation": 0.6},
        })
    elif student_id == "s_2077":
        p.update({
            "acc": {"Physics": 0.74, "Maths": 0.68, "Chemistry": 0.74},
            "speed": 0.55, "guess_prob": 0.22, "r2w": 0.2, "w2r": 0.02, "skip_prob": 0.05,
            "revisit_prob": 0.2, "mark_prob": 0.02,
            "error_mix": {"careless": 0.6, "calculation": 0.4},
        })
    elif student_id == "s_3110":
        w = IMPROVER_W[test_id]
        p.update({
            "acc": {"Physics": 0.7, "Maths": 0.68, "Chemistry": 0.7},
            "speed": 1.0, "revisit_prob": 0.1 + 0.8 * (1 - w), "skip_prob": 0.15,
            "weak": {
                "rotational_motion": (0.35 * w, 1 + 1.2 * w),
                "thermodynamics": (0.45 * w, 1 + 0.5 * w),
                "electrochemistry": (0.40 * w, 1 + 0.4 * w),
            },
            "error_mix": {"concept": 0.7, "calculation": 0.3},
        })
    return p


# Forced outcomes so the persona truth matches the real handwritten photos in photos/real/.
PHOTO_OVERRIDES = {
    # s_3110 weak concepts: rotational_motion Q4, thermodynamics Q22, electrochemistry Q24.
    # Wrong in GT1, fixed in GT2 and GT3 (the "resolved" story is scripted, not left to chance).
    "att_9012": {"Q4": {"approach": "OTHER", "correct": False}, "Q22": {"correct": False}, "Q24": {"correct": False}},
    "att_9013": {"Q11": {"approach": "A1", "correct": True}, "Q4": {"correct": True}, "Q22": {"correct": True},
                 "Q24": {"correct": True}},
    "att_9015": {"Q19": {"approach": "A2", "correct": True}, "Q4": {"correct": True}, "Q22": {"correct": True},
                 "Q24": {"correct": True}},
    "att_8912": {"Q20": {"approach": "OTHER", "correct": False}},  # off-topic photo (low-confidence case)
}
