"""Bundle runner = plays Argo Indexed Jobs. A 'job worker' is a plain function fn(test_id, attempt_ids)
that handles one bundle (100 students in the design). Bundles run in parallel processes."""
from __future__ import annotations

import time
from concurrent.futures import ProcessPoolExecutor
from typing import Callable

from mindmap.common import db


def split(ids: list[str], size: int) -> list[list[str]]:
    return [ids[i:i + size] for i in range(0, len(ids), size)]


def _timed(fn: Callable, test_id: str, ids: list[str]) -> tuple[int, float]:
    t0 = time.time()
    rows = fn(test_id, ids)
    return rows, time.time() - t0


def run_fan_out(stage: str, test_id: str, fn: Callable, ids: list[str], size: int, force: bool = False,
                workers: int = 3) -> dict:
    """Run every bundle of a stage that is not already done; record each in stage_run."""
    bundles = split(ids, size)
    with db.connect() as con:
        if force:
            con.execute("DELETE FROM stage_run WHERE test_id=%s AND stage=%s", (test_id, stage))
        done = {r[0] for r in con.execute(
            "SELECT bundle FROM stage_run WHERE test_id=%s AND stage=%s AND status='done'", (test_id, stage))}
        con.commit()
    todo = [i for i in range(len(bundles)) if i not in done]
    rows = 0
    if todo:
        with ProcessPoolExecutor(max_workers=min(workers, len(todo))) as pool:
            futs = {i: pool.submit(_timed, fn, test_id, bundles[i]) for i in todo}
            with db.connect() as con:
                for i, f in futs.items():
                    n, secs = f.result()
                    rows += n
                    con.execute(
                        """INSERT INTO stage_run (test_id, stage, bundle, status, n_items, rows_written, seconds, finished_at)
                           VALUES (%s,%s,%s,'done',%s,%s,%s,now()) ON CONFLICT (test_id, stage, bundle) DO UPDATE SET
                           status='done', n_items=EXCLUDED.n_items, rows_written=EXCLUDED.rows_written,
                           seconds=EXCLUDED.seconds, finished_at=now()""",
                        (test_id, stage, i, len(bundles[i]), n, secs))
                con.commit()
    return {"bundles": len(bundles), "ran": len(todo), "skipped_done": len(bundles) - len(todo), "rows": rows}
