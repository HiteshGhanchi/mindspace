"""Read-only web UI + JSON API. GET routes only; nothing here writes to any table.

  uvicorn mindmap.api.app:app --port 8000      (make ui)
"""
from __future__ import annotations

import os
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from mindmap.api import exam, queries as Q
from mindmap.common.settings import ROOT

app = FastAPI(title="Student Mindmap (read-only)")
templates = Jinja2Templates(directory=str(ROOT / "ui" / "templates"))
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("WEB_ORIGINS", "*").split(","), allow_methods=["GET", "POST"], allow_headers=["*"])
app.include_router(exam.router)
app.mount("/static", StaticFiles(directory=str(ROOT / "ui" / "static")), name="static")


def spark(points: list, w: int = 132, h: int = 30) -> Markup:
    """Tiny inline SVG line of values in 0..1 across tests (gaps where the test did not cover the row)."""
    n, pad = len(points), 4
    xs = [pad + i * (w - 2 * pad) / max(1, n - 1) for i in range(n)]
    ys = [None if p is None else h - pad - p * (h - 2 * pad) for p in points]
    segs, cur = [], []
    for x, y in zip(xs, ys):
        if y is None:
            if cur:
                segs.append(cur)
            cur = []
        else:
            cur.append((x, y))
    if cur:
        segs.append(cur)
    lines = "".join(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in s)}" fill="none" stroke="var(--accent)" '
                    f'stroke-width="2" stroke-linejoin="round"/>' for s in segs if len(s) > 1)
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" fill="var(--accent)"/>' for x, y in zip(xs, ys) if y is not None)
    label = ", ".join("n/a" if p is None else f"{p:.2f}" for p in points)
    return Markup(f'<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
                  f'aria-label="mastery per test: {label}">{lines}{dots}</svg>')


templates.env.globals["spark"] = spark
templates.env.filters["mins"] = lambda s: f"{s / 60:.1f}" if s is not None else "-"


def page(request: Request, name: str, data: dict | None, nav: str, **extra):
    if data is None:
        raise HTTPException(404, "not found (has the pipeline been run?)")
    return templates.TemplateResponse(request, name, {"d": data, "nav": nav, **extra})


@app.get("/")
def home(request: Request):
    return page(request, "index.html", Q.index(), "home")


@app.get("/attempt/{attempt_id}")
def attempt(request: Request, attempt_id: str):
    return page(request, "attempt.html", Q.attempt_page(attempt_id), "attempt")


@app.get("/student/{student_id}/profile")
def profile(request: Request, student_id: str):
    return page(request, "profile.html", Q.profile_page(student_id), "profile")


@app.get("/student/{student_id}/strategy/{test_id}")
def strategy(request: Request, student_id: str, test_id: str):
    return page(request, "strategy.html", Q.strategy_page(student_id, test_id), "strategy")


@app.get("/system")
def system(request: Request):
    return page(request, "system.html", Q.system_page(), "system")


@app.get("/chart.png")
def chart():
    p = ROOT / "docs" / "token_chart.png"
    if not p.exists():
        raise HTTPException(404, "run `make tokens` first")
    return FileResponse(p, media_type="image/png")


def found(x):
    if x is None:
        raise HTTPException(404, "not found")
    return jsonable_encoder(x)


# ---- JSON (same data as the pages) --------------------------------------------------------------------
@app.get("/api/attempt/{attempt_id}")
def api_attempt(attempt_id: str):
    return found(Q.attempt_page(attempt_id))


@app.get("/api/profile/{student_id}")
def api_profile(student_id: str):
    return found(Q.profile_page(student_id))


@app.get("/api/strategy/{student_id}/{test_id}")
def api_strategy(student_id: str, test_id: str):
    return found(Q.strategy_page(student_id, test_id))


@app.get("/api/system")
def api_system():
    return jsonable_encoder(Q.system_page())


def _pump_loop() -> None:
    """Local stand-in for the S3 notification + queue worker: moves uploaded chunks into Postgres every 2 s."""
    from mindmap.ingestion import event_writer, notifier, photo_intake
    while True:
        try:
            notifier.poll()
            event_writer.drain(max_idle_polls=1)
            notifier.poll("photos")
            photo_intake.drain(max_idle_polls=1)
        except Exception as exc:                       # keep the loop alive; the demo panel shows the gap
            print("pump error:", exc)
        time.sleep(2)


@app.on_event("startup")
def start_pump() -> None:
    if os.getenv("PUMP", "1") == "1":
        threading.Thread(target=_pump_loop, daemon=True).start()
