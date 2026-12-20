"""Photo intake = queue worker for rough-work photos (production: KEDA-scaled, like the event writer).

Per photo: size/type check -> blur/blank check (Laplacian variance, numpy; same result as OpenCV) -> perceptual hash
(duplicate detection within the attempt) -> one rough_work_ref row.

status:   accepted | duplicate | rejected
quality:  good | blurry | blank          (blurry/blank are rejected: the student is asked to re-take)
Only accepted + good photos are ever sent to the AI.
"""
from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from mindmap.common import db, queue, s3
from mindmap.common.logging import get_logger
from mindmap.common.settings import rules, settings
from mindmap.ingestion.imgcheck import laplacian_var, phash

log = get_logger("photo_intake")
MANIFEST = Path(__file__).resolve().parents[2] / "photos" / "manifest.json"


def assess(data: bytes) -> dict:
    """Pure function: bytes -> {status, reason, quality, blur_score, phash}. No I/O, unit-testable."""
    r = rules()["photos"]
    if len(data) > r["max_bytes"]:
        return {"status": "rejected", "reason": "too_large", "quality": None, "blur_score": None, "phash": None}
    try:
        im = Image.open(BytesIO(data))
        fmt = im.format
        im.load()
    except Exception:
        return {"status": "rejected", "reason": "not_an_image", "quality": None, "blur_score": None, "phash": None}
    if f"image/{(fmt or '').lower()}" not in r["allowed_types"]:
        return {"status": "rejected", "reason": f"unsupported_type:{fmt}", "quality": None, "blur_score": None,
                "phash": None}
    im = ImageOps.exif_transpose(im).convert("L")
    ph = phash(im)
    scale = r["analysis_max_side"] / max(im.size)
    if scale < 1:
        im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
    arr = np.asarray(im)
    blur = laplacian_var(arr)
    if float(arr.std()) < r["blank_stddev_max"]:
        quality, reason = "blank", "blank_page"
    elif blur < r["blur_laplacian_min"]:
        quality, reason = "blurry", "too_blurry"
    else:
        quality, reason = "good", None
    return {"status": "accepted" if quality == "good" else "rejected", "reason": reason, "quality": quality,
            "blur_score": round(blur, 1), "phash": ph}


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def parse_key(key: str) -> tuple[str, str, str, str, int]:
    tenant, test, attempt, qid, fname = key.split("/")
    return tenant[1:], test, attempt, qid, int(fname.split(".")[0])


def _manifest() -> dict:
    if not MANIFEST.exists():
        return {}
    return {(e["attempt_id"], e["question_id"], e["slot"]): e for e in json.loads(MANIFEST.read_text())}


def store(con, key: str, data: bytes, manifest: dict) -> dict:
    tenant, test, attempt, qid, slot = parse_key(key)
    row = con.execute("SELECT tenant_id, test_id FROM attempt WHERE attempt_id=%s", (attempt,)).fetchone()
    if row != (tenant, test):
        raise ValueError("photo key does not match the attempt")
    if not con.execute("SELECT 1 FROM question WHERE test_id=%s AND question_id=%s", (test, qid)).fetchone():
        raise ValueError(f"unknown question {qid} for {test}")
    if not 1 <= slot <= rules()["ingestion"]["max_photos_per_question"]:
        raise ValueError(f"slot {slot} out of range")
    photo_id = f"ph_{attempt}_{qid}_{slot}"
    a = assess(data)
    dup_of = None
    with con.transaction():
        if a["status"] == "accepted":
            maxd = rules()["photos"]["phash_duplicate_distance"]
            others = con.execute(
                "SELECT photo_id, question_id, slot, phash FROM rough_work_ref "
                "WHERE attempt_id=%s AND status='accepted' AND photo_id<>%s", (attempt, photo_id)).fetchall()
            for pid, oq, os_, oph in others:
                if oph and hamming(a["phash"], oph) <= maxd:
                    if (qid, slot) < (oq, os_):      # earlier slot wins, whatever the arrival order
                        con.execute("UPDATE rough_work_ref SET status='duplicate', duplicate_of=%s, "
                                    "reason='duplicate_photo' WHERE photo_id=%s", (photo_id, pid))
                    else:
                        a.update(status="duplicate", reason="duplicate_photo")
                        dup_of = pid
                    break
        m = manifest.get((attempt, qid, slot), {})
        con.execute(
            """INSERT INTO rough_work_ref (photo_id, attempt_id, question_id, slot, s3_key, status, phash,
                   blur_score, quality, is_real, duplicate_of, reason, note)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (attempt_id, question_id, slot) DO UPDATE SET
                   s3_key=EXCLUDED.s3_key, status=EXCLUDED.status, phash=EXCLUDED.phash,
                   blur_score=EXCLUDED.blur_score, quality=EXCLUDED.quality, duplicate_of=EXCLUDED.duplicate_of,
                   reason=EXCLUDED.reason""",
            (photo_id, attempt, qid, slot, key, a["status"], a["phash"], a["blur_score"], a["quality"],
             bool(m.get("is_real")), dup_of, a["reason"], m.get("note")))
    return {"photo_id": photo_id, **a, "duplicate_of": dup_of}


def drain(max_idle_polls: int = 2) -> dict:
    stats = {"accepted": 0, "duplicate": 0, "rejected": 0, "failed": 0}
    name, idle, manifest = settings().sqs_photo_queue, 0, _manifest()
    with db.connect() as con:
        while idle < max_idle_polls:
            msgs = queue.receive(name, n=10, wait=1)
            idle = idle + 1 if not msgs else 0
            for m in msgs:
                try:
                    res = store(con, m["body"]["key"], s3.get_bytes(m["body"]["key"], m["body"]["bucket"]), manifest)
                    stats[res["status"]] += 1
                    queue.delete(name, m["receipt"])
                except Exception as exc:        # stays on the queue -> retried -> photo-dlq
                    stats["failed"] += 1
                    log.error("failed %s: %s", m["body"].get("key"), exc)
    return stats
