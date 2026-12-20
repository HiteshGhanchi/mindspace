"""Generate all seed outputs (deterministic). Usage: python -m seed.generate [out_dir]

Outputs (committed):
  reference.json                 tenant, tests, questions+approaches, students, attempts
  telemetry/personas/{att}.jsonl raw device events for the 3 personas (12 attempts)
  telemetry/class_{test}.jsonl.gz raw device events for ~200 background students
  truth/persona_truth.json       ground truth per persona attempt/question (drives photos + recorded rulings)
  truth/class_truth_{test}.jsonl.gz  approach used per class attempt/question (stands in for class rulings)
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import random
import statistics
import sys
from pathlib import Path

from .catalog import TENANT, TESTS, build_questions
from .personas import (N_CLASS, PERSONA_ATTEMPTS, PERSONAS, PHOTO_OVERRIDES, Q14_EXCESS_S,
                       class_params, persona_params)
from .sim import simulate_attempt

OUT = Path(__file__).resolve().parent / "out"


def _gz_write(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as gz:
        gz.write(("\n".join(lines) + "\n").encode())


def _dump(o) -> str:
    return json.dumps(o, separators=(",", ":"), ensure_ascii=False, sort_keys=False)


def build(out: Path = OUT) -> dict:
    tests, questions, students, attempts = [], {}, [], []
    for tid, name, kind, status, seq, dur, start, sections in TESTS:
        t = {"test_id": tid, "tenant_id": TENANT["tenant_id"], "name": name, "kind": kind,
             "status": status, "seq": seq, "duration_min": dur, "start": start + "Z", "sections": sections,
             "window_closes_at": (dt.datetime.fromisoformat(start) + dt.timedelta(minutes=dur + 120)).isoformat() + "Z"}
        tests.append(t)
        questions[tid] = build_questions(tid, sections)

    for sid, meta in PERSONAS.items():
        students.append({"student_id": sid, "tenant_id": TENANT["tenant_id"], "name": meta["name"],
                         "persona": meta["persona"], "is_background": False})
    class_ids = [f"b_{i:03d}" for i in range(1, N_CLASS + 1)]
    for sid in class_ids:
        students.append({"student_id": sid, "tenant_id": TENANT["tenant_id"],
                         "name": f"Class student {sid[2:]}", "persona": None, "is_background": True})

    taken = [t for t in tests if t["status"] == "taken"]
    medians: dict[str, int] = {}   # test -> class median (lower) time of correct king's-property solvers on Q14

    # --- class (needed first: persona Q14 time is calibrated against its king's-property median)
    for t in taken:
        tid = t["test_id"]
        qs, start = questions[tid], dt.datetime.fromisoformat(t["start"][:-1])
        ev_lines, truth_lines, q14_a1 = [], [], []
        for sid in class_ids:
            rng = random.Random(f"{sid}-{tid}")
            aid = f"att_{tid}_{sid}"
            gap = None
            if rng.random() < 0.04:
                g0 = rng.randint(300, 1800)
                gap = (g0, g0 + rng.randint(300, 540))
            res = simulate_attempt(aid, t, qs, class_params(sid), rng, start, gap=gap)
            attempts.append({"attempt_id": aid, "student_id": sid, "test_id": tid, "total_s": res["total_s"]})
            ev_lines += [_dump(e) for e in res["events"]]
            for qid, tr in res["truth"].items():
                truth_lines.append(_dump({"attempt_id": aid, "question_id": qid, "approach_id": tr["approach_id"],
                                          "correct": tr["correct"], "time_s": tr["time_s"]}))
                if qid == "Q14" and tr["correct"] and tr["approach_id"] == "Q14_A1":
                    q14_a1.append(tr["time_s"])
        medians[tid] = statistics.median_low(q14_a1)
        _gz_write(out / "telemetry" / f"class_{tid}.jsonl.gz", ev_lines)
        _gz_write(out / "truth" / f"class_truth_{tid}.jsonl.gz", truth_lines)

    # --- personas
    persona_truth = {}
    (out / "telemetry" / "personas").mkdir(parents=True, exist_ok=True)
    for sid, per_test in PERSONA_ATTEMPTS.items():
        for t in taken:
            tid, aid = t["test_id"], per_test[t["test_id"]]
            qs, start = questions[tid], dt.datetime.fromisoformat(t["start"][:-1])
            rng = random.Random(f"{sid}-{tid}")
            overrides = dict(PHOTO_OVERRIDES.get(aid, {}))
            if sid == "s_1042":
                overrides["Q14"] = {"approach": "A2", "time": medians[tid] + Q14_EXCESS_S[tid], "correct": True}
            gap = (400, 1000) if (sid == "s_2077" and tid == "GT1") else None  # 10 min offline demo (spans 2 chunk windows)
            res = simulate_attempt(aid, t, qs, persona_params(sid, tid), rng, start, overrides, gap)
            attempts.append({"attempt_id": aid, "student_id": sid, "test_id": tid, "total_s": res["total_s"]})
            with open(out / "telemetry" / "personas" / f"{aid}.jsonl", "w") as f:
                f.write("\n".join(_dump(e) for e in res["events"]) + "\n")
            persona_truth[aid] = {"student_id": sid, "test_id": tid, "questions": res["truth"]}

    (out / "truth").mkdir(parents=True, exist_ok=True)
    with open(out / "truth" / "persona_truth.json", "w") as f:
        json.dump(persona_truth, f, indent=1)
    ref = {"tenant": TENANT, "tests": tests, "questions": [q for t in tests for q in questions[t["test_id"]]],
           "students": students, "attempts": attempts, "q14_class_a1_median_s": medians}
    with open(out / "reference.json", "w") as f:
        json.dump(ref, f, indent=1, ensure_ascii=False)
    return ref


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT
    ref = build(out)
    print(f"tests={len(ref['tests'])} questions={len(ref['questions'])} students={len(ref['students'])} "
          f"attempts={len(ref['attempts'])} -> {out}")
