"""The public API as deployed: FastAPI behind API Gateway (HTTP API) through Mangum. Same routers as the local app,
without the server-rendered pages and without the local polling 'pump' (S3 notifications and queue-triggered Lambdas replace it)."""
from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from mindmap.api import exam, read

app = FastAPI(title="Student Mindmap API")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("WEB_ORIGINS", "http://localhost:5173").split(","),
                   allow_methods=["GET", "POST"], allow_headers=["*"])
app.include_router(exam.router)
app.include_router(read.router)


@app.get("/health")
def health() -> dict:
    return {"ok": True, "env": os.getenv("ENV")}
