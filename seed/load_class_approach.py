"""Load recorded class approach labels (seed/out/truth/class_truth_*.jsonl.gz) into class_approach."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import psycopg

from mindmap.common.settings import settings

OUT = Path(__file__).resolve().parent / "out"


def main() -> int:
    n = 0
    with psycopg.connect(settings().database_url) as con, con.cursor() as cur:
        cur.execute("TRUNCATE class_approach")
        for f in sorted((OUT / "truth").glob("class_truth_*.jsonl.gz")):
            with gzip.open(f, "rt") as fh:
                rows = [(r["attempt_id"], r["question_id"], r["approach_id"])
                        for r in map(json.loads, fh) if r["approach_id"]]
            cur.executemany("INSERT INTO class_approach VALUES (%s,%s,%s)", rows)
            n += len(rows)
    print(f"class_approach: {n} rows")
    return n


if __name__ == "__main__":
    main()
