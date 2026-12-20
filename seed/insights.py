"""Write recorded AI insights to fixtures/insight/. Usage: python -m seed.insights  (needs `make analyze`)

SYNTHESISED, not real model output: each fixture is the deterministic template insight built from the
attempt's own Layer 2 summary (the same code path that is the production fallback), so every number and
reference verifies. One case is deliberately wrong to exercise the Sonnet retry (att_8813: Haiku quotes
a number that is not in the prompt).  AI_MODE=live|batch overwrites these with real replies.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from mindmap.common import db
from mindmap.memory import layer2_insight as L

FX = Path(__file__).resolve().parents[1] / "fixtures" / "insight"
COLS = ["totals", "sections", "concepts", "diagnoses", "time_sinks", "behaviour", "wrong_items"]


def write(attempt: str, tier: str, ins: dict, source: str) -> None:
    FX.mkdir(parents=True, exist_ok=True)
    model = "claude-haiku-5-5" if tier == "haiku" else "claude-sonnet-5-5"
    (FX / f"{attempt}__insight.{tier}.json").write_text(json.dumps(
        {"prompt_type": "insight", "subject": f"{attempt}:insight", "model": model, "source": source, "response": ins},
        indent=1) + "\n")


def main() -> None:
    n = 0
    with db.connect() as con:
        rows = con.execute("SELECT a.attempt_id, a.test_id, a.student_id FROM attempt a JOIN student s USING (student_id) "
                           "JOIN test t USING (test_id) WHERE NOT s.is_background ORDER BY a.student_id, t.seq").fetchall()
        last: dict[str, str] = {}                  # previous headline per student, as the pipeline will see it
        for a, tid, sid in rows:
            summ = dict(zip(COLS, con.execute(f"SELECT {', '.join(COLS)} FROM test_summary WHERE attempt_id=%s",
                                              (a,)).fetchone()))
            kind = con.execute("SELECT kind FROM test WHERE test_id=%s", (tid,)).fetchone()[0]
            _, _, refs = L.build_prompt({"test_id": tid, "kind": kind}, summ, None)
            d = L.draft_insight(tid, summ, refs, last.get(sid))
            last[sid] = d["headline"]
            rng = random.Random(f"insight-{a}")
            for f in d["findings"]:
                f["confidence"] = round(min(0.95, f["confidence"] + rng.uniform(-0.03, 0.03)), 2)
            src = "synthesised: template insight built from the attempt's Layer 2 summary"
            if a == "att_8813":      # Haiku quotes a number that is not in the prompt -> verification fails -> Sonnet
                bad = {**d, "headline": d["headline"].rstrip(".") + ", about 12.7 minutes in total."}
                write(a, "haiku", bad, "synthesised: UNVERIFIABLE NUMBER on purpose")
                write(a, "sonnet", d, src)
            else:
                write(a, "haiku", d, src)
            n += 1
    print(f"fixtures/insight: {n} attempts")


if __name__ == "__main__":
    main()
