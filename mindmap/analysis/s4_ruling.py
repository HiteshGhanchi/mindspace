"""S4 = AI CALL #1: rule on the rough work of every triaged question (one call per question).

Per bundle: build prompts -> cache lookup -> (misses) Haiku -> validate -> retry on Sonnet when the reply
is invalid or confidence < 0.7 -> store. Photos are the only per-student content sent; no telemetry rows.
"""
from __future__ import annotations

from collections import defaultdict
from io import BytesIO

from PIL import Image, ImageOps
from psycopg.types.json import Jsonb

from mindmap.ai import cache, ledger
from mindmap.ai.client import AIRequest, FixtureMissing, get_client
from mindmap.ai.prompts import ruling as P
from mindmap.ai.schemas import Ruling, parse_json, validate_ruling
from mindmap.common import db, s3
from mindmap.common.logging import get_logger
from mindmap.common.settings import rules, settings

log = get_logger("s4_ruling")


def load_inputs(con, attempt_ids: list[str]) -> list[dict]:
    """One dict per selected (attempt, question): question + facts + approaches + photo refs."""
    rows = con.execute(
        """SELECT t.attempt_id, a.test_id, t.question_id, t.labels, t.time_ratio, t.speed_bucket,
                  f.final_answer, f.status, q.section, q.concept, q.difficulty, q.stem, q.answer_key
           FROM triage t JOIN attempt a USING (attempt_id)
           JOIN question_fact f USING (attempt_id, question_id)
           JOIN question q ON q.test_id=a.test_id AND q.question_id=t.question_id
           WHERE t.attempt_id = ANY(%s) AND t.selected ORDER BY t.attempt_id, length(t.question_id), t.question_id""",
        (attempt_ids,)).fetchall()
    appr = defaultdict(list)
    for tid, qid, aid, label, spec, steps in con.execute(
            "SELECT test_id, question_id, approach_id, label, is_specified, reference_steps FROM approach "
            "ORDER BY approach_id"):
        appr[(tid, qid)].append({"approach_id": aid, "label": label, "is_specified": spec, "reference_steps": steps})
    for k in appr:
        appr[k].sort(key=lambda a: (a["approach_id"].endswith("OTHER"), a["approach_id"]))
    photos = defaultdict(list)
    for a, q, key, ph in con.execute(
            "SELECT attempt_id, question_id, s3_key, phash FROM rough_work_ref WHERE attempt_id = ANY(%s) "
            "AND status='accepted' AND quality='good' ORDER BY slot", (attempt_ids,)):
        photos[(a, q)].append((key, ph))
    out = []
    for a, tid, q, labels, ratio, bucket, ans, status, sec, concept, diff, stem, key in rows:
        ph = photos[(a, q)][:rules()["ai"].get("max_photos_per_ruling", 4)]
        out.append({"attempt_id": a, "test_id": tid, "question_id": q, "labels": labels, "time_ratio": ratio,
                    "speed_bucket": bucket, "student_answer": ans, "status": status, "section": sec,
                    "concept": concept, "difficulty": diff, "stem": stem, "answer_key": key,
                    "approaches": appr[(tid, q)], "photo_keys": [k for k, _ in ph],
                    "photo_hashes": [h for _, h in ph], "n_photos": len(ph)})
    return out


def prompt_for(item: dict) -> tuple[str, str]:
    return P.SYSTEM, P.build_user_text(item)


def fetch_images(item: dict) -> list[tuple[bytes, int, int]]:
    side, out = rules()["ai"]["image_max_side"], []
    for key in item["photo_keys"]:
        im = ImageOps.exif_transpose(Image.open(BytesIO(s3.get_bytes(key, settings().s3_bucket_photos)))).convert("RGB")
        im.thumbnail((side, side))
        buf = BytesIO()
        im.save(buf, "JPEG", quality=85)
        out.append((buf.getvalue(), im.width, im.height))
    return out


def _try(item: dict, resp) -> tuple[Ruling | None, str | None]:
    """Validate one model reply. Returns (ruling, None) or (None, reason)."""
    if isinstance(resp, Exception):
        return None, f"call failed: {resp}"
    ids = [a["approach_id"] for a in item["approaches"]]
    spec = next(a["approach_id"] for a in item["approaches"] if a["is_specified"])
    try:
        return validate_ruling(parse_json(resp.text), ids, spec), None
    except Exception as exc:
        return None, str(exc).splitlines()[0][:120]


def run_bundle(test_id: str, attempt_ids: list[str], client=None) -> int:
    ai = rules()["ai"]
    client = client or get_client()
    mode, version = client.mode, ai["prompt_versions"]["ruling"]
    main_model, retry_model = settings().ai_model_main, settings().ai_model_retry
    lock, stats = cache.KeyLock(), {"hit": 0, "haiku": 0, "sonnet": 0, "failed": 0}
    with db.connect() as con:
        items = load_inputs(con, attempt_ids)
        con.commit()
        pending, waiting = [], []
        for it in items:
            system, user = prompt_for(it)
            it["system"], it["user"] = system, user
            it["subject"] = f"{it['attempt_id']}:{it['question_id']}"
            it["ihash"] = cache.input_hash(version, main_model, system, user, *sorted(it["photo_hashes"]))
            hit = cache.get(con, it["subject"], "ruling", it["ihash"], version)
            if hit:
                _store(con, it, hit)
                ledger.record(con, subject=it["subject"], test_id=test_id, prompt_type="ruling", model=hit["model"],
                              mode=mode, input_tokens=0, output_tokens=0, cache_hit=True)
                stats["hit"] += 1
            else:
                tok = lock.try_lock(it["subject"], "ruling", it["ihash"], version)
                (pending if tok else waiting).append((it, tok))
        con.commit()

        def make_req(it, model):
            return AIRequest("ruling", it["subject"], model, it["system"], it["user"], it["images"],
                             ai["max_output_tokens"])

        for it, _ in pending:
            it["images"] = fetch_images(it)           # also needed to price the prompt (image tokens)
        first = {r.custom_id: r for r in (make_req(it, main_model) for it, _ in pending)}
        replies = client.complete_many(list(first.values()))
        retry_items, results = [], {}
        for it, tok in pending:
            req = make_req(it, main_model)
            resp = replies[req.custom_id]
            stats["haiku"] += 1
            if not isinstance(resp, Exception):
                ledger.record(con, subject=it["subject"], test_id=test_id, prompt_type="ruling", model=main_model,
                              mode=resp.mode, provider=resp.provider, input_tokens=resp.input_tokens, output_tokens=resp.output_tokens)
            ruling, why = _try(it, resp)
            results[it["subject"]] = (ruling, main_model, False)
            # A bigger model cannot fix a photo that belongs to another question: skip the (19x dearer) Sonnet retry for off_topic.
            if ruling is None or (ruling.confidence < ai["ruling_min_confidence"] and ruling.error_type != "off_topic"):
                it["why_retry"] = why or f"confidence {ruling.confidence} < {ai['ruling_min_confidence']}"
                retry_items.append(it)
        if retry_items:
            r2 = client.complete_many([make_req(it, retry_model) for it in retry_items])
            for it in retry_items:
                resp = r2[make_req(it, retry_model).custom_id]
                stats["sonnet"] += 1
                if not isinstance(resp, Exception):
                    ledger.record(con, subject=it["subject"], test_id=test_id, prompt_type="ruling",
                                  model=retry_model, mode=resp.mode, provider=resp.provider, input_tokens=resp.input_tokens,
                                  output_tokens=resp.output_tokens, is_retry=True)
                ruling, why = _try(it, resp)
                old = results[it["subject"]][0]
                log.info("retry on Sonnet %s (%s) -> %s", it["subject"], it["why_retry"],
                         f"approach={ruling.approach_id} conf={ruling.confidence}" if ruling else f"still invalid: {why}")
                if ruling is not None:
                    results[it["subject"]] = (ruling, retry_model, True)
                elif old is not None:
                    results[it["subject"]] = (old, main_model, True)     # keep the valid low-confidence one
        for it, tok in pending:
            ruling, model, retried = results[it["subject"]]
            if ruling is None:
                stats["failed"] += 1
                log.error("no valid ruling for %s", it["subject"])
            else:
                out = {"ruling": ruling.model_dump(), "model": model, "retried": retried}
                cache.put(con, it["subject"], "ruling", it["ihash"], version, out, model)
                _store(con, it, out)
            lock.release(it["subject"], "ruling", it["ihash"], version, tok)
        con.commit()
        for it, _ in waiting:                                      # another worker owns these keys
            out = cache.wait_for(con, it["subject"], "ruling", it["ihash"], version)
            if out:
                _store(con, it, out)
        con.commit()
    log.info("%s bundle: %s", test_id, stats)
    return stats["hit"] + stats["haiku"] - stats["failed"]


def _store(con, it: dict, out: dict) -> None:
    r = out["ruling"]
    con.execute(
        """INSERT INTO ai_ruling (attempt_id, question_id, approach_id, matches_specified, other_description,
               error_type, error_step, checks, confidence, model, retried_on_sonnet)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (attempt_id, question_id) DO UPDATE SET approach_id=EXCLUDED.approach_id,
               matches_specified=EXCLUDED.matches_specified, other_description=EXCLUDED.other_description,
               error_type=EXCLUDED.error_type, error_step=EXCLUDED.error_step, checks=EXCLUDED.checks,
               confidence=EXCLUDED.confidence, model=EXCLUDED.model, retried_on_sonnet=EXCLUDED.retried_on_sonnet""",
        (it["attempt_id"], it["question_id"], r["approach_id"], r["matches_specified"], r["other_description"],
         r["error_type"], r["error_step"], Jsonb(r["checks"]), r["confidence"], out["model"], out["retried"]))
