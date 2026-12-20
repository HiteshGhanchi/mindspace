"""Expected-marks model for a plan. Deliberately small and fully explained: every term below is
documented in docs/ and every constant lives in config/rules.yaml (strategy:).

Per section s (n questions, marks +4 / -1), plan gives time T_s minutes:
  need_s  = class_typical_s x student_speed_s          minutes to attempt all n at the student's pace
  cap     : an overrunner (trait strength sigma) gets need cut and accuracy dented by the per-question cap
  f_s     = min(1, T_s / need_s)                        share of the section that gets attempted
  a_s     = accuracy x position bonus x trait penalties (late rush on the last section, second guessing)
  marks_s = n x f_s x (4 a_s - (1 - a_s))
"""
from __future__ import annotations

from mindmap.common.settings import rules


def section_marks(m: dict, sec: str, minutes: float, pos: int, plan: dict) -> tuple[float, dict]:
    c, tr = rules()["strategy"], m["traits"]
    s = m["sections"][sec]
    k = c["cap_factor"][plan["cap_min"]]
    sig = tr.get("overruns_hard_questions", 0.0)
    need = max(0.1, s["typical_min"] * s["speed"] * (1 - c["cap_need_cut"] * sig * k))
    acc = s["acc"] * (1 - c["cap_acc_loss"] * sig * k) * c["position_bonus"][pos]
    review = plan["endgame"] == "review5"
    if pos == 2:                                          # last section: tired and rushing
        pen = c["late_rush_penalty"] * tr.get("late_rush", 0.0) * (c["review_late_rush_left"] if review else 1.0)
        acc *= 1 - pen
    acc *= 1 - c["second_guess_penalty"] * tr.get("second_guessing", 0.0) * (0.5 if review else 1.0)
    if s["speed"] < c["rushed_speed_below"] and minutes >= s["typical_min"] and s["class_acc"] is not None:
        acc += c["rushed_gap_closed"] * max(0.0, s["class_acc"] - acc)   # given real time, a rusher slows down
    acc = max(0.0, min(1.0, acc))
    f = min(1.0, minutes / need)
    marks = m["n_per_section"] * f * (m["marks_correct"] * acc + m["marks_wrong"] * (1 - acc))
    return marks, {"need_min": round(need, 1), "attempted": round(f, 2), "acc": round(acc, 2), "marks": round(marks, 1)}


def score_plan(m: dict, plan: dict) -> tuple[float, dict]:
    parts, total = {}, 0.0
    for pos, sec in enumerate(plan["order"]):
        mk, d = section_marks(m, sec, plan["box"][sec], pos, plan)
        parts[sec] = d
        total += mk
    return round(total, 1), parts
