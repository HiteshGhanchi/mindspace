"""The queue Lambdas reuse one connection between invocations, so each unit of work must commit or roll back by itself."""
import json

import pytest

from handlers import photo_intake as ph_handler
from mindmap.common import db


class FakeCon:
    closed = False
    def __init__(self): self.commits = self.rollbacks = 0
    def commit(self): self.commits += 1
    def rollback(self): self.rollbacks += 1


def sqs(key):
    return {"Records": [{"messageId": "m1", "body": json.dumps({"bucket": "b", "key": key})}]}


def test_photo_handler_commits_each_photo(monkeypatch):
    con = FakeCon()
    monkeypatch.setattr(ph_handler, "_con", con)
    monkeypatch.setattr(ph_handler.s3, "get_bytes", lambda k, b: b"x")
    monkeypatch.setattr(ph_handler.photo_intake, "store", lambda c, k, d, m: {"status": "accepted", "quality": "good", "reason": None})
    assert ph_handler.handler(sqs("t001/DM1/a/Q1/1.jpg")) == {"batchItemFailures": []}
    assert con.commits == 1 and con.rollbacks == 0


def test_photo_handler_rolls_back_and_reports_the_failed_message(monkeypatch):
    con = FakeCon()
    monkeypatch.setattr(ph_handler, "_con", con)
    monkeypatch.setattr(ph_handler.s3, "get_bytes", lambda k, b: b"x")
    def boom(*a): raise ValueError("bad photo")
    monkeypatch.setattr(ph_handler.photo_intake, "store", boom)
    assert ph_handler.handler(sqs("t001/DM1/a/Q1/1.jpg")) == {"batchItemFailures": [{"itemIdentifier": "m1"}]}
    assert con.rollbacks == 1 and con.commits == 0
