"""Student-app side of photo upload: ONE call for all links, then PUT each file."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import httpx

PHOTOS = Path(__file__).resolve().parents[2] / "photos"


def upload_photos(attempt_id: str, files: list[tuple[str, int, Path]], api_base: str = "http://127.0.0.1:8001") -> int:
    """files: (question_id, slot, path). Slots must be 1..n per question, in order."""
    counts = Counter(q for q, _, _ in files)
    resp = httpx.post(f"{api_base}/v1/photo-links", json={
        "attempt_id": attempt_id, "items": [{"question_id": q, "count": n} for q, n in counts.items()]})
    resp.raise_for_status()
    links = {(l["question_id"], l["slot"]): l for l in resp.json()["links"]}
    for q, slot, path in files:
        ctype = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
        httpx.put(links[(q, slot)]["url"], content=path.read_bytes(), headers={"Content-Type": ctype}).raise_for_status()
    return len(files)
