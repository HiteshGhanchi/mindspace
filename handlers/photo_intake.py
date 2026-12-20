"""Lambda: photo queue -> photo intake (size/type, blur/blank, pHash, rough_work_ref row)."""
from __future__ import annotations

import json

from handlers.sqs import run_batch
from mindmap.common import db, s3
from mindmap.ingestion import photo_intake

_con = None


def handler(event, context=None):
    global _con
    if _con is None or _con.closed:
        _con = db.connect()

    def work(t):
        try:
            res = photo_intake.store(_con, t["key"], s3.get_bytes(t["key"], t["bucket"]), {})
            _con.commit()                 # the connection is reused between invocations: commit explicitly
        except Exception:
            _con.rollback()
            raise
        print(json.dumps({"level": "info", "key": t["key"], "status": res["status"], "quality": res["quality"], "reason": res["reason"]}))
    return run_batch(event, work)
