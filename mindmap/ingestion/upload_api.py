"""Tiny upload-link API: hands the device a pre-signed PUT URL for one chunk.

The device never holds S3 credentials and never talks to the database; this is the only
synchronous endpoint on the ingestion path (production: API Gateway + Lambda or a small service).
"""
from __future__ import annotations

import threading
import time

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from mindmap.common import db, s3
from mindmap.ingestion.models import chunk_key

app = FastAPI(title="upload-link API")


class LinkRequest(BaseModel):
    attempt_id: str
    seq_from: int
    seq_to: int


@app.post("/v1/upload-link")
def upload_link(req: LinkRequest) -> dict:
    with db.connect() as con:
        row = con.execute("SELECT tenant_id, test_id, status FROM attempt WHERE attempt_id=%s",
                          (req.attempt_id,)).fetchone()
    if not row:
        raise HTTPException(404, "unknown attempt")
    key = chunk_key(row[0], row[1], req.attempt_id, req.seq_from, req.seq_to)
    return {"key": key, "url": s3.presign_put(key), "expires_in": 900}


def start_in_thread(port: int = 8001) -> uvicorn.Server:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return server
