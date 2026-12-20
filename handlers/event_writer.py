"""Lambda: chunk queue -> event writer. Thin: parsing lives in handlers/sqs.py, the logic in mindmap/ingestion/event_writer.py."""
from __future__ import annotations

import json

from handlers.sqs import run_batch
from mindmap.common import db
from mindmap.ingestion import event_writer

_con = None


def _connection():
    global _con
    if _con is None or _con.closed:                 # reused across warm invocations
        _con = db.connect()
    return _con


def handler(event, context=None):
    def work(t):
        con = _connection()
        try:
            res = event_writer.handle(con, t)
            con.commit()
        except Exception:
            con.rollback()
            raise
        print(json.dumps({"level": "info", "key": t["key"], **res}))
    try:
        return run_batch(event, work)
    except Exception:
        globals()["_con"] = None
        raise
