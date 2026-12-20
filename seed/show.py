"""Print sample seed data: questions with approaches, and one persona's raw events."""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent / "out"


def main(attempt: str = "att_8812") -> None:
    ref = json.loads((OUT / "reference.json").read_text())
    qs = {(q["test_id"], q["question_id"]): q for q in ref["questions"]}
    print("== Question bank ==")
    by_test = collections.Counter(q["test_id"] for q in ref["questions"])
    print("questions per test:", dict(by_test))
    for key in [("GT1", "Q14"), ("GT1", "Q17"), ("GT1", "Q4")]:
        q = qs[key]
        print(f"\n{q['test_id']} {q['question_id']}  {q['section']}  {q['qtype']}  concept={q['concept']}  "
              f"difficulty={q['difficulty']}  key={q['answer_key']}")
        print(f"  stem: {q['stem']}")
        for a in q["approaches"]:
            star = "*" if a["is_specified"] else " "
            print(f"  {star} {a['approach_id']:<10} {a['label']}")
        if q["approaches"][0]["reference_steps"]:
            for i, s in enumerate(q["approaches"][0]["reference_steps"], 1):
                print(f"      step {i}: {s}")

    print(f"\n== Raw events for {attempt} (s_1042, GT1) ==")
    events = [json.loads(l) for l in (OUT / "telemetry" / "personas" / f"{attempt}.jsonl").read_text().splitlines()]
    print(f"{len(events)} events; by type:", dict(collections.Counter(e["type"] for e in events)))
    order = []
    for e in events:
        if e["type"] == "question_entered" and e["question_id"] not in order:
            order.append(e["question_id"])
    print("navigation order:", " ".join(order))
    print("\nfirst 6 events:")
    for e in events[:6]:
        print(" ", json.dumps(e))
    print("\nall Q14 events:")
    for e in events:
        if e["question_id"] == "Q14":
            print(" ", json.dumps(e))
    print("\nlast 3 events:")
    for e in events[-3:]:
        print(" ", json.dumps(e))
    print(f"\nclass median (lower) time of Q14 king's-property solvers: "
          f"{ref['q14_class_a1_median_s']}")


if __name__ == "__main__":
    main(*(sys.argv[1:2]))
