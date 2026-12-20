"""Logging setup shared by all workers."""
from __future__ import annotations

import logging as _logging


def get_logger(name: str) -> _logging.Logger:
    if not _logging.getLogger().handlers:
        _logging.basicConfig(level=_logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    _logging.getLogger().setLevel(_logging.INFO)          # Lambda pre-installs a WARNING-level handler: without this INFO lines vanish
    for noisy in ("httpx", "httpcore", "botocore", "boto3", "urllib3"):
        _logging.getLogger(noisy).setLevel(_logging.WARNING)
    return _logging.getLogger(name)
