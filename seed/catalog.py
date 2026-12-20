"""Question bank: layout, concepts, approaches and stems. Pure data + a deterministic builder."""
from __future__ import annotations

import random

TENANT = {"tenant_id": "001", "name": "Demo Academy"}

# Test layout (scaled down: 30 questions / 60 min instead of 90 / 180).
# Section order inside the paper is Physics Q1-10, Maths Q11-20, Chemistry Q21-30 so that
# Q14 (king's property) is a Maths question, as in the brief.
SECTIONS = [("Physics", 1, 10), ("Maths", 11, 20), ("Chemistry", 21, 30)]

TESTS = [  # (test_id, name, kind, status, seq, duration_min, start (UTC), sections)
    ("GT1", "Grand Test 1", "mock", "taken", 1, 60, "2026-09-06T10:00:00", ["Physics", "Maths", "Chemistry"]),
    ("GT2", "Grand Test 2", "mock", "taken", 2, 60, "2026-10-04T10:00:00", ["Physics", "Maths", "Chemistry"]),
    ("HW1", "Homework 1 (Maths)", "homework", "taken", 3, 40, "2026-10-18T17:00:00", ["Maths"]),
    ("GT3", "Grand Test 3", "mock", "taken", 4, 60, "2026-11-08T10:00:00", ["Physics", "Maths", "Chemistry"]),
    ("GT4", "Grand Test 4", "mock", "upcoming", 5, 60, "2026-12-27T10:00:00", ["Physics", "Maths", "Chemistry"]),
]

CONCEPTS = {  # position in the section -> concept (same positions in every test)
    "Physics": ["kinematics", "laws_of_motion", "work_energy", "rotational_motion", "gravitation",
                "electrostatics", "current_electricity", "magnetism", "optics", "modern_physics"],
    "Maths": ["differentiation", "matrices", "vectors", "definite_integrals", "conic_sections",
              "probability", "integration_by_parts", "complex_numbers", "sequences_series",
              "quadratic_equations"],
    "Chemistry": ["mole_concept", "thermodynamics", "chemical_equilibrium", "electrochemistry",
                  "chemical_kinetics", "periodic_trends", "chemical_bonding",
                  "organic_named_reactions", "coordination_compounds", "s_block"],
}

# concept -> (A1 label = specified/most efficient, A2, A3, three reference steps for A1).
# Approach IDs are fixed per question: {qid}_A1, {qid}_A2, {qid}_A3, {qid}_OTHER.
APPROACHES = {
    "kinematics": ("equations of motion", "area under v-t graph", "calculus (integrate a)",
                   ["Fix axis and signs", "Pick the matching kinematic equation", "Substitute and solve"]),
    "laws_of_motion": ("free-body diagram + F=ma", "pseudo-force in accelerating frame", "energy method",
                       ["Draw free-body diagram", "Write F=ma along each axis", "Solve the constraint equations"]),
    "work_energy": ("work-energy theorem", "force integration", "kinematics + F=ma",
                    ["Identify initial and final states", "Sum work of all forces", "Equate to change in KE"]),
    "rotational_motion": ("torque about a convenient point", "energy conservation", "force + F=ma per particle",
                          ["Choose the axis", "Write torque and moment of inertia", "Apply tau = I alpha"]),
    "gravitation": ("energy conservation", "force integration", "orbital formulas",
                    ["Write total energy at both points", "Use GM/r potential", "Solve for the unknown"]),
    "electrostatics": ("Gauss law", "direct integration of Coulomb", "potential method",
                       ["Pick a Gaussian surface", "Find enclosed charge", "Apply flux = q/eps0"]),
    "current_electricity": ("Kirchhoff loop rules", "series-parallel reduction", "node potential method",
                            ["Label currents", "Write loop equations", "Solve the linear system"]),
    "magnetism": ("Biot-Savart with symmetry", "Ampere law", "force on moving charge",
                  ["Identify symmetry", "Write field of one element", "Integrate over the source"]),
    "optics": ("lens/mirror formula", "ray diagram", "Snell law chain",
               ["Apply sign convention", "Use 1/v - 1/u = 1/f", "Compute magnification"]),
    "modern_physics": ("energy level formula", "conservation laws", "de Broglie relation",
                       ["Write photon/electron energy", "Apply conservation", "Solve for the unknown"]),
    "differentiation": ("quotient + chain rule", "logarithmic differentiation", "first principles",
                        ["Identify the outer and inner functions", "Apply quotient and chain rule",
                         "Simplify the numerator"]),
    "matrices": ("row reduction", "adjoint method", "eigenvalue method",
                 ["Write augmented matrix", "Row reduce", "Read the solution"]),
    "vectors": ("component form", "scalar triple product", "geometric construction",
                ["Write vectors in components", "Apply dot/cross product", "Simplify"]),
    "definite_integrals": ("king's property", "substitution", "by parts",
                           ["Write I = integral of f(a+b-x)", "Add the two forms: 2I = integral of a simple function",
                            "Evaluate and halve"]),
    "conic_sections": ("parametric form", "focus-directrix property", "coordinate geometry",
                       ["Write the parametric point", "Apply the condition", "Solve for the parameter"]),
    "probability": ("complement counting", "tree diagram", "Bayes theorem",
                    ["Define events", "Count favourable outcomes", "Divide by total"]),
    "integration_by_parts": ("by parts (LIATE choice)", "tabular method", "substitution first",
                             ["Choose u by LIATE", "Apply uv minus integral of v du (watch signs)", "Evaluate limits"]),
    "complex_numbers": ("polar form", "algebraic form", "geometric (Argand) method",
                        ["Convert to polar form", "Apply De Moivre", "Convert back"]),
    "sequences_series": ("telescoping sum", "standard formulae", "difference method",
                         ["Find the general term", "Split into partial fractions", "Cancel and sum"]),
    "quadratic_equations": ("sum/product of roots", "discriminant", "factorisation",
                            ["Write sum and product of roots", "Form the target expression", "Substitute"]),
    "mole_concept": ("stoichiometric ratio", "equivalent concept", "dimensional analysis",
                     ["Balance the equation", "Convert to moles", "Apply the mole ratio"]),
    "thermodynamics": ("first-law bookkeeping", "state-function path", "Hess law",
                       ["Identify the process", "Apply dU = q + w", "Use state functions"]),
    "chemical_equilibrium": ("ICE table", "Le Chatelier reasoning", "reaction quotient",
                             ["Set up ICE table", "Write Kc expression", "Solve for x"]),
    "electrochemistry": ("Nernst equation", "Faraday laws", "cell potential tables",
                         ["Write half reactions", "Compute E0 cell", "Apply Nernst correction"]),
    "chemical_kinetics": ("integrated rate law", "half-life shortcut", "Arrhenius equation",
                          ["Identify the order", "Pick the integrated rate law", "Solve for k or t"]),
    "periodic_trends": ("periodic trend rules", "effective nuclear charge", "electron configuration",
                        ["Locate the elements", "Apply the trend", "Compare"]),
    "chemical_bonding": ("VSEPR", "MO theory", "hybridisation",
                         ["Count electron pairs", "Predict geometry", "Deduce bond angle/polarity"]),
    "organic_named_reactions": ("mechanism tracing", "reagent-product recall", "retrosynthesis",
                                ["Identify the reaction type", "Trace the mechanism", "Write the product"]),
    "coordination_compounds": ("CFT splitting", "VBT hybridisation", "EAN rule",
                               ["Find oxidation state", "Fill d-orbitals", "Predict magnetic moment"]),
    "s_block": ("trend recall", "reaction equations", "group comparison",
                ["Recall the group trend", "Apply to the case", "Compare"]),
}

# Hand-written stems for the two showcase concepts, per test.
Q14_STEMS = {  # king's property
    "GT1": ("Evaluate the integral of sin x / (sin x + cos x) from 0 to pi/2.", "B", ["pi/2", "pi/4", "pi/8", "1"]),
    "GT2": ("Evaluate the integral of x sin x / (1 + cos^2 x) from 0 to pi.", "C", ["pi^2/2", "pi^2", "pi^2/4", "pi/4"]),
    "HW1": ("Evaluate the integral of sin^3 x / (sin^3 x + cos^3 x) from 0 to pi/2.", "A", ["pi/4", "pi/2", "1", "pi/3"]),
    "GT3": ("Evaluate the integral of ln(1 + tan x) from 0 to pi/4.", "A", ["(pi/8) ln 2", "(pi/4) ln 2", "ln 2", "pi/8"]),
    "GT4": ("Evaluate the integral of sqrt(sin x) / (sqrt(sin x) + sqrt(cos x)) from 0 to pi/2.", "B", ["pi/2", "pi/4", "1", "pi/8"]),
}
Q17_STEMS = {  # integration by parts; SIGN_ERR is the option a sign slip lands on
    "GT1": ("Evaluate the integral of x^2 cos x from 0 to pi.", "A", ["-2 pi", "2 pi", "pi^2", "0"]),
    "GT2": ("Evaluate the integral of x sin x from 0 to pi/2.", "A", ["1", "-1", "pi/2", "0"]),
    "HW1": ("Evaluate the integral of x ln x from 1 to e.", "A", ["(e^2+1)/4", "(e^2-1)/4", "e^2/2", "1/4"]),
    "GT3": ("Evaluate the integral of x e^x from 0 to 1.", "A", ["1", "-1", "e-1", "0"]),
    "GT4": ("Evaluate the integral of x cos x from 0 to pi.", "B", ["2", "-2", "0", "pi"]),
}
SIGN_ERR_ANSWER = {"GT1": "B", "GT2": "B", "HW1": "B", "GT3": "B", "GT4": "A"}

# Stems that match the student's real handwritten photos (photos/real/). (test, qid) -> (stem, key, qtype)
REAL_STEMS = {
    ("GT1", "Q4"): ("A mass m on a smooth horizontal table is joined by a string through a hole to a hanging "
                    "mass M. Find the angular frequency of small radial oscillations about the circular orbit "
                    "(numerical factor in units of sqrt(g/r0)).", "2", "numerical"),
    ("GT2", "Q11"): ("If g(x) = R with R = sqrt((x-1)/(x^4+1)), find g'(x). "
                     "(A) (1+4x^3-3x^4) / (2 (x^4+1)^2 R)  (B) (1-4x^3+3x^4) / (2 (x^4+1)^2 R)  "
                     "(C) (x^4+1-4x^3) / (2 (x^4+1)^2 R)  (D) (1+4x^3+3x^4) / (2 (x^4+1)^2 R)", "A", "MCQ"),
    ("GT3", "Q19"): ("Find the sum of the two middle terms of the AP -4/3, -1, -2/3, ..., 4 1/3.", "3", "numerical"),
}

SUFFIXES = ["A1", "A2", "A3", "OTHER"]


def _title(concept: str) -> str:
    return concept.replace("_", " ")


def build_questions(test_id: str, sections: list[str], seed: int = 7) -> list[dict]:
    """Deterministic question list for one test."""
    rng = random.Random(f"{seed}-{test_id}")
    out = []
    for section, lo, hi in SECTIONS:
        if section not in sections:
            continue
        for pos, qn in enumerate(range(lo, hi + 1)):
            qid = f"Q{qn}"
            concept = CONCEPTS[section][pos]
            a1, a2, a3, steps = APPROACHES[concept]
            difficulty = rng.choices([1, 2, 3, 4, 5], weights=[8, 24, 32, 24, 12])[0]
            qtype = "MCQ" if rng.random() < 0.7 else "numerical"
            if qtype == "MCQ":
                key = rng.choice("ABCD")
            else:
                key = str(rng.randint(2, 99))
            stem = f"[{section}] {_title(concept)}: practice problem {test_id}-{qid}."
            if concept == "definite_integrals":
                text, key, opts = Q14_STEMS[test_id]
                qtype, difficulty = "MCQ", 4
                stem = text + " " + " ".join(f"({c}) {o}" for c, o in zip("ABCD", opts))
            elif concept == "integration_by_parts":
                text, key, opts = Q17_STEMS[test_id]
                qtype, difficulty = "MCQ", 3
                stem = text + " " + " ".join(f"({c}) {o}" for c, o in zip("ABCD", opts))
            if (test_id, qid) in REAL_STEMS:
                stem, key, qtype = REAL_STEMS[(test_id, qid)]
            labels = {"A1": a1, "A2": a2, "A3": a3, "OTHER": "other method"}
            out.append({
                "test_id": test_id, "question_id": qid, "section": section, "qtype": qtype,
                "answer_key": key, "concept": concept, "difficulty": difficulty, "stem": stem,
                "approaches": [
                    {"approach_id": f"{qid}_{s}", "label": labels[s], "is_specified": s == "A1",
                     "reference_steps": steps if s == "A1" else []}
                    for s in SUFFIXES
                ],
            })
    return out
