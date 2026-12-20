"""Write recorded AI strategy replies to fixtures/strategy/. Usage: python -m seed.strategies GT4 (after the profile)

SYNTHESISED, not real model output. For each student the 'model' picks a candidate, nudges boxes/cap by
under 10% and explains with numbers taken from its own prompt. Deliberate cases:
  s_2077  Haiku moves a box by +15% (invalid) -> Sonnet answers correctly
  s_3110  Haiku picks P2 (more Maths time, same score as P1: habits break the tie)
AI_MODE=live|batch overwrites these with real replies.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from mindmap.common import db
from mindmap.strategy import run as R

FX = Path(__file__).resolve().parents[1] / "fixtures" / "strategy"


def write(sid: str, test: str, tier: str, resp: dict, source: str) -> None:
    FX.mkdir(parents=True, exist_ok=True)
    model = "claude-haiku-5-5" if tier == "haiku" else "claude-sonnet-5-5"
    (FX / f"{sid}__{test}.{tier}.json").write_text(json.dumps(
        {"prompt_type": "strategy", "subject": f"{sid}:{test}", "model": model, "source": source, "response": resp}, indent=1) + "\n")


def why_lines(prep: dict, plan: dict, cap: float) -> list[str]:
    m, first = prep["model"], plan["order"][0]
    d = m["sections"][first]
    out = [f"{first} first: {round(100 * d['acc'])}% accuracy there against {round(100 * d['class_acc'])}% for the class."]
    habits = [h for h in prep["ctx"]["habits"]]
    if habits:
        name, st, ratio = habits[0].split()[1], habits[0].split()[2], habits[0].split()[3]
        out.append(f"Cap each question at {cap:g} min because {name.replace('_', ' ')} is {st} ({ratio} tests).")
    if plan["endgame"] == "review5":
        out.append("Keep the last 5 min for review so late answers are re-checked.")
    return out[:3]


def main(test: str = "GT4") -> None:
    with db.connect() as con:
        for (sid,) in con.execute("SELECT student_id FROM student WHERE NOT is_background AND student_id IN (SELECT student_id FROM profile_snapshot) ORDER BY 1").fetchall():
            prep = R.prepare(con, sid, test)
            cands = prep["cands"]
            pick = cands[1] if sid == "s_3110" else cands[0]
            box = dict(pick["box"])
            cap = pick["cap_min"]
            if sid == "s_1042":                              # nudge: 1.5 min from Maths to Chemistry, cap 5 -> 4.5
                a, b = pick["order"][0], pick["order"][-1]
                box[a] -= 1.5
                box[b] += 0.5
                cap = 4.5
            resp = {"chosen": pick["id"], "section_order": pick["order"], "time_box_min": box, "per_question_cap_min": cap,
                    "endgame": pick["endgame"], "rules": pick["rules"][:4], "why": why_lines(prep, pick, cap)}
            src = "synthesised from the candidates (code), numbers taken from the prompt"
            if sid == "s_2077":
                bad = dict(box)
                first = pick["order"][0]
                bad[first] = round(box[first] * 1.15, 1)
                write(sid, test, "haiku", {**resp, "time_box_min": bad}, "synthesised: BOX +15% on purpose (invalid)")
                write(sid, test, "sonnet", resp, src)
            else:
                write(sid, test, "haiku", resp, src)
    print(f"fixtures/strategy written for {test}")


if __name__ == "__main__":
    main(*sys.argv[1:2])
