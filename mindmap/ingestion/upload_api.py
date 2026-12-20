"""Tiny upload-link API: hands the device a pre-signed PUT URL for one chunk.

The device never holds S3 credentials and never talks to the database; this is the only
synchronous endpoint on the ingestion path (production: API Gateway + Lambda or a small service).
"""
from __future__ import annotations

import threading
import time

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from mindmap.common import db, s3
from mindmap.common.settings import settings, rules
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


class PhotoItem(BaseModel):
    question_id: str
    count: int = Field(ge=1)
    ext: str = "jpg"


class PhotoLinksRequest(BaseModel):
    attempt_id: str
    items: list[PhotoItem]


@app.post("/v1/photo-links")
def photo_links(req: PhotoLinksRequest) -> dict:
    """One call returns every pre-signed link the student needs (max 4 photos per question)."""
    cap = rules()["ingestion"]["max_photos_per_question"]
    totals: dict[str, int] = {}
    for it in req.items:
        totals[it.question_id] = totals.get(it.question_id, 0) + it.count
    if any(n > cap for n in totals.values()):
        raise HTTPException(422, f"max {cap} photos per question")
    with db.connect() as con:
        row = con.execute("SELECT tenant_id, test_id FROM attempt WHERE attempt_id=%s", (req.attempt_id,)).fetchone()
        if not row:
            raise HTTPException(404, "unknown attempt")
        known = {r[0] for r in con.execute("SELECT question_id FROM question WHERE test_id=%s", (row[1],))}
    bad = sorted(set(totals) - known)
    if bad:
        raise HTTPException(422, f"questions not in {row[1]}: {bad}")
    links, slots = [], {}
    for it in req.items:
        for _ in range(it.count):
            slots[it.question_id] = slots.get(it.question_id, 0) + 1
            n = slots[it.question_id]
            key = f"t{row[0]}/{row[1]}/{req.attempt_id}/{it.question_id}/{n}.{it.ext}"
            links.append({"question_id": it.question_id, "slot": n, "key": key,
                          "url": s3.presign_put(key, bucket=settings().s3_bucket_photos)})
    return {"links": links, "expires_in": 900}


def start_in_thread(port: int = 8001):
    import uvicorn                      # local server only; not packaged for Lambda
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return server
