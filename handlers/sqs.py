"""Shared helpers for the SQS-triggered Lambdas."""
from __future__ import annotations

import json
from typing import Callable
from urllib.parse import unquote_plus


def targets(body: str) -> list[dict]:
    """One SQS message body -> [{'bucket','key'}]. Accepts a real S3 notification (Records[].s3) and the local notifier's {'bucket','key'}."""
    data = json.loads(body)
    if "Records" in data:
        return [{"bucket": r["s3"]["bucket"]["name"], "key": unquote_plus(r["s3"]["object"]["key"])}
                for r in data["Records"] if r.get("eventSource") == "aws:s3" and r["eventName"].startswith("ObjectCreated")]
    if "bucket" in data and "key" in data:
        return [{"bucket": data["bucket"], "key": data["key"]}]
    return []                                      # e.g. the s3:TestEvent message: nothing to do


def run_batch(event: dict, work: Callable[[dict], None]) -> dict:
    """Process every record; return only the failed ones so SQS retries just those (then the DLQ after 5 receives)."""
    failures = []
    for rec in event.get("Records", []):
        try:
            for t in targets(rec["body"]):
                work(t)
        except Exception as exc:                   # noqa: BLE001 - report and let SQS retry this message
            print(json.dumps({"level": "error", "message_id": rec.get("messageId"), "error": f"{type(exc).__name__}: {exc}"[:300]}))
            failures.append({"itemIdentifier": rec["messageId"]})
    return {"batchItemFailures": failures}
