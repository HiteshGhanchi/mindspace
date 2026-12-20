"""Read-only JSON API: everything the web app's report pages show. GET only; shared by the local app and the Lambda API."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse

from mindmap.api import queries as Q
from mindmap.common.settings import ROOT

router = APIRouter()


def found(x):
    if x is None:
        raise HTTPException(404, "not found")
    return jsonable_encoder(x)


@router.get("/api/attempt/{attempt_id}")
def attempt(attempt_id: str):
    """Feedback for one attempt: totals, sections, time sinks, mistakes, insight, actions, 'over time' strip."""
    return found(Q.attempt_page(attempt_id))


@router.get("/api/profile/{student_id}")
def profile(student_id: str):
    """Profile timeline across tests: traits, skills, concepts with status chips, actions given and judged."""
    return found(Q.profile_page(student_id))


@router.get("/api/strategy/{student_id}/{test_id}")
def strategy(student_id: str, test_id: str):
    """The pre-exam plan with candidates, validation and the exact prompt."""
    return found(Q.strategy_page(student_id, test_id))


@router.get("/api/system")
def system():
    """Token ledger, cost per test, cache hits, stage runs."""
    return jsonable_encoder(Q.system_page())


@router.get("/chart.png")
def chart():
    p = ROOT / "docs" / "token_chart.png"
    if not p.exists():
        raise HTTPException(404, "chart not built")
    return FileResponse(p, media_type="image/png")
