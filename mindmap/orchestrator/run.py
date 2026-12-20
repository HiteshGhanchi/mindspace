"""Stage runner (plays Argo): runs stages for a test in order and waits at barriers.

  python -m mindmap.orchestrator.run GT1 GT2 HW1 GT3 [--only s1_facts,s2_class_stats] [--force] [--bundle-size 100]
"""
from __future__ import annotations

import argparse
import math
import time

from mindmap.common import db
from mindmap.common.logging import get_logger
from mindmap.orchestrator.bundles import run_fan_out
from mindmap.orchestrator.stages import BY_NAME, STAGES

log = get_logger("orchestrator")


def stage_complete(con, test_id: str, stage: str, n_bundles: int) -> bool:
    n = con.execute("SELECT count(*) FROM stage_run WHERE test_id=%s AND stage=%s AND status='done'",
                    (test_id, stage)).fetchone()[0]
    return n >= n_bundles


def run_test(test_id: str, only: list[str] | None = None, force: bool = False, size: int = 100) -> None:
    with db.connect() as con:
        ids = [r[0] for r in con.execute(
            "SELECT attempt_id FROM attempt WHERE test_id=%s AND status IN ('submitted','analysed') "
            "ORDER BY attempt_id", (test_id,))]
    n_bundles = math.ceil(len(ids) / size)
    print(f"\n== {test_id}: {len(ids)} attempts -> {n_bundles} bundles of up to {size} ==")
    for st in STAGES:
        if only and st.name not in only:
            continue
        if st.needs:
            with db.connect() as con:
                need_bundles = n_bundles if BY_NAME[st.needs].kind == "fan_out" else 1
                ok = stage_complete(con, test_id, st.needs, need_bundles)
            print(f"  barrier: {st.name} waits for {st.needs} ... {'all bundles done' if ok else 'NOT COMPLETE'}")
            if not ok:
                raise SystemExit(f"{st.needs} is not complete for {test_id}; run it first")
        t0 = time.time()
        if st.kind == "fan_out":
            res = run_fan_out(st.name, test_id, st.fn, ids, size, force)
            print(f"  {st.name:<15} fan-out {res['bundles']} bundles (ran {res['ran']}, already done {res['skipped_done']}), "
                  f"{res['rows']} rows, {time.time() - t0:.1f}s   - {st.note}")
        else:
            with db.connect() as con:
                if force:
                    con.execute("DELETE FROM stage_run WHERE test_id=%s AND stage=%s", (test_id, st.name))
                    con.commit()
                done = con.execute("SELECT 1 FROM stage_run WHERE test_id=%s AND stage=%s AND status='done'",
                                   (test_id, st.name)).fetchone()
            if done:
                print(f"  {st.name:<15} already done, skipped")
                continue
            rows = st.fn(test_id)
            with db.connect() as con:
                con.execute("INSERT INTO stage_run VALUES (%s,%s,0,'done',%s,%s,%s,now()) ON CONFLICT "
                            "(test_id, stage, bundle) DO UPDATE SET status='done', rows_written=EXCLUDED.rows_written, "
                            "finished_at=now()", (test_id, st.name, len(ids), rows, time.time() - t0))
                con.commit()
            print(f"  {st.name:<15} single job, {rows} rows, {time.time() - t0:.1f}s   - {st.note}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tests", nargs="*", help="test ids (default: all taken tests in order)")
    ap.add_argument("--only", help="comma separated stage names")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--bundle-size", type=int, default=100)
    a = ap.parse_args()
    tests = a.tests
    if not tests:
        with db.connect() as con:
            tests = [r[0] for r in con.execute("SELECT test_id FROM test WHERE status='taken' ORDER BY seq")]
    for t in tests:
        run_test(t, a.only.split(",") if a.only else None, a.force, a.bundle_size)


if __name__ == "__main__":
    main()
