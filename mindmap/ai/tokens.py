"""Offline token estimates (deterministic, no network). Used for recorded mode and for budgets.

Text: word pieces, long words split every 4 chars, digits and punctuation one token each, x1.15 to
approximate the current Claude tokenizer. Images: width*height/750 after the downscale we apply.
Live and batch modes log the REAL usage numbers returned by the API instead.
"""
from __future__ import annotations

import math
import re

_PIECE = re.compile(r"[A-Za-z]+|\d|[^\sA-Za-z\d]")


def count_text(text: str) -> int:
    n = 0
    for m in _PIECE.findall(text):
        n += math.ceil(len(m) / 4) if m.isalpha() and len(m) > 4 else 1
    return math.ceil(n * 1.15)


def image_tokens(width: int, height: int, max_side: int = 1024) -> int:
    scale = min(1.0, max_side / max(width, height))
    return math.ceil(width * scale * height * scale / 750)
