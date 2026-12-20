"""Chunk wire format + validation. A chunk is one gzip JSON object holding a contiguous run of events."""
from __future__ import annotations

import gzip
import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

EventType = Literal[
    "attempt_started", "attempt_submitted", "question_entered", "question_left", "answer_set",
    "answer_cleared", "marked_for_review", "unmarked", "app_backgrounded", "app_foregrounded",
    "connection_lost", "connection_restored", "strategy_nudge_shown", "strategy_nudge_followed",
]


class Event(BaseModel):
    event_id: str
    attempt_id: str
    seq_no: int = Field(ge=1)
    client_ts: datetime
    mono_ms: int
    type: EventType
    question_id: str | None = None
    payload: dict = {}


class Chunk(BaseModel):
    attempt_id: str
    tenant_id: str
    test_id: str
    chunk_no: int = Field(ge=1)
    seq_from: int = Field(ge=1)
    seq_to: int
    events: list[Event]

    @model_validator(mode="after")
    def _check(self):
        seqs = [e.seq_no for e in self.events]
        if seqs != list(range(self.seq_from, self.seq_to + 1)):
            raise ValueError("events must be contiguous and match seq_from..seq_to")
        if any(e.attempt_id != self.attempt_id for e in self.events):
            raise ValueError("event attempt_id does not match chunk attempt_id")
        return self

    @property
    def key(self) -> str:
        return chunk_key(self.tenant_id, self.test_id, self.attempt_id, self.seq_from, self.seq_to)


def chunk_key(tenant: str, test: str, attempt: str, seq_from: int, seq_to: int) -> str:
    return f"t{tenant}/{test}/{attempt}/{seq_from}-{seq_to}.json.gz"


def encode(payload: dict) -> bytes:
    return gzip.compress(json.dumps(payload, separators=(",", ":")).encode(), mtime=0)


def decode(data: bytes) -> dict:
    return json.loads(gzip.decompress(data))
