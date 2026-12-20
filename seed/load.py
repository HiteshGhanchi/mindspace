"""Load seed/out/reference.json into Postgres (idempotent: truncates reference + attempt rows)."""
from __future__ import annotations

import json
from pathlib import Path

import psycopg

from mindmap.common.settings import settings

OUT = Path(__file__).resolve().parent / "out"


def main() -> None:
    ref = json.loads((OUT / "reference.json").read_text())
    tenant_id = ref["tenant"]["tenant_id"]
    with psycopg.connect(settings().database_url) as con, con.cursor() as cur:
        cur.execute("TRUNCATE tenant CASCADE")
        cur.execute("TRUNCATE ai_cache, token_ledger")      # a reseed starts the AI cache and ledger from zero
        cur.execute("INSERT INTO tenant VALUES (%s, %s)", (tenant_id, ref["tenant"]["name"]))
        for t in ref["tests"]:
            cur.execute("INSERT INTO test VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (t["test_id"], tenant_id, t["name"], t["kind"], t["status"], t["seq"],
                         t["duration_min"], t["window_closes_at"]))
        for q in ref["questions"]:
            cur.execute("INSERT INTO question (test_id,question_id,section,qtype,answer_key,concept,difficulty,stem)"
                        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (q["test_id"], q["question_id"], q["section"], q["qtype"], q["answer_key"],
                         q["concept"], q["difficulty"], q["stem"]))
            for a in q["approaches"]:
                cur.execute("INSERT INTO approach VALUES (%s,%s,%s,%s,%s,%s)",
                            (q["test_id"], q["question_id"], a["approach_id"], a["label"],
                             a["is_specified"], json.dumps(a["reference_steps"])))
        for s in ref["students"]:
            cur.execute("INSERT INTO student VALUES (%s,%s,%s,%s,%s)",
                        (s["student_id"], s["tenant_id"], s["name"], s["persona"], s["is_background"]))
        for a in ref["attempts"]:
            cur.execute("INSERT INTO attempt (attempt_id,tenant_id,student_id,test_id) VALUES (%s,%s,%s,%s)",
                        (a["attempt_id"], tenant_id, a["student_id"], a["test_id"]))
    from seed import load_class_approach
    load_class_approach.main()
    print(f"loaded: {len(ref['tests'])} tests, {len(ref['questions'])} questions, "
          f"{len(ref['students'])} students, {len(ref['attempts'])} attempts")


if __name__ == "__main__":
    main()
