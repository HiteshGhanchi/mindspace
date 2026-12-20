"""AI client with three modes, chosen by AI_MODE:

  recorded  replay JSON from fixtures/ (default; offline, deterministic)
  live      one API call per request, each gated by the Redis token bucket        (Case B)
  batch     write JSONL, submit a Message Batch, poll, read results                (Case A, 50% cheaper)

Callers hand over a list of AIRequest and get back {custom_id: AIResponse | Exception}. In live and
batch mode every successful response is saved under fixtures/ so recorded mode can replay it.
No `temperature` is sent: Claude Haiku 5.5 / Sonnet 5.5 do not accept it.
"""
from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from mindmap.ai import tokens
from mindmap.ai.ratelimit import make_bucket
from mindmap.common.logging import get_logger
from mindmap.common.settings import ROOT, rules, settings

FIXTURES = ROOT / "fixtures"
log = get_logger("ai_client")


class FixtureMissing(Exception):
    pass


@dataclass
class AIRequest:
    prompt_type: str
    subject: str                     # e.g. "att_8812:Q14"
    model: str
    system: str
    user_text: str
    images: list[tuple[bytes, int, int]] = field(default_factory=list)   # (jpeg bytes, width, height)
    max_tokens: int = 1500

    @property
    def tier(self) -> str:
        return "haiku" if "haiku" in self.model else "sonnet"

    @property
    def custom_id(self) -> str:
        return re.sub(r"[^A-Za-z0-9_-]", "-", f"{self.subject}-{self.tier}")[:64]

    def est_input_tokens(self) -> int:
        img = sum(tokens.image_tokens(w, h, rules()["ai"]["image_max_side"]) for _, w, h in self.images)
        return tokens.count_text(self.system) + tokens.count_text(self.user_text) + img


@dataclass
class AIResponse:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    mode: str
    estimated: bool = False
    provider: str = "recorded"          # claude | recorded: who actually produced this reply
    notice: str | None = None            # shown to the user when we fell back (budget used, provider error)


def fixture_path(req: AIRequest, root: Path = FIXTURES) -> Path:
    return root / req.prompt_type / f"{req.subject.replace(':', '__')}.{req.tier}.json"


def save_fixture(req: AIRequest, resp: AIResponse, source: str, root: Path = FIXTURES) -> None:
    """Keep every live reply so recorded mode can replay it. Best-effort: on Lambda the code folder is read-only, and a failed
    save must never turn a paid-for reply into an error."""
    try:
        path = fixture_path(req, root)
        path.parent.mkdir(parents=True, exist_ok=True)
        body: dict = {"prompt_type": req.prompt_type, "subject": req.subject, "model": req.model, "source": source}
        try:
            from mindmap.ai.schemas import parse_json
            body["response"] = parse_json(resp.text)
        except Exception:
            body["response_text"] = resp.text
        path.write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n")
    except OSError as exc:
        log.warning("fixture not saved (%s): %s", path if "path" in dir() else req.subject, exc)


class RecordedClient:
    mode = "recorded"

    def __init__(self, root: Path = FIXTURES):
        self.root = root

    def complete_many(self, reqs: list[AIRequest]) -> dict:
        out: dict = {}
        for r in reqs:
            path = fixture_path(r, self.root)
            if not path.exists():
                out[r.custom_id] = FixtureMissing(str(path.relative_to(self.root.parent)))
                continue
            fx = json.loads(path.read_text())
            text = fx["response_text"] if "response_text" in fx else json.dumps(fx["response"], separators=(",", ":"))
            out[r.custom_id] = AIResponse(text, r.est_input_tokens(), tokens.count_text(text), r.model,
                                          self.mode, estimated=True)
        return out


def _content(req: AIRequest) -> list[dict]:
    blocks = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                           "data": base64.b64encode(b).decode()}} for b, _, _ in req.images]
    return blocks + [{"type": "text", "text": req.user_text}]


def _params(req: AIRequest) -> dict:
    """No `temperature` (Haiku/Sonnet 5.5 reject or ignore it). Thinking is off for these JSON-only calls and effort is
    set per prompt type from rules.yaml: thinking tokens would otherwise be billed as output. Haiku accepts
    thinking disabled; Sonnet 5.5 takes {"type": "between_tools"} instead (disabled is a 400 there)."""
    ai = rules()["ai"]
    thinking = {"type": "disabled"} if "haiku" in req.model else {"type": "between_tools"}
    return {"model": req.model, "max_tokens": req.max_tokens, "system": req.system,
            "thinking": thinking, "output_config": {"effort": ai["effort"].get(req.prompt_type, "low")},
            "messages": [{"role": "user", "content": _content(req)}]}


def _text(message) -> str:
    return "".join(b.text for b in message.content if getattr(b, "type", "") == "text")


class LiveClient:
    mode = "live"

    def __init__(self, sdk=None, limiter=None, fixtures_root: Path = FIXTURES):
        if sdk is None:
            import anthropic
            sdk = anthropic.Anthropic()
        rl = rules()["ai"]["rate_limit"]
        self.sdk = sdk
        self.limiter = limiter or make_bucket("anthropic-live", rl["requests_per_second"], rl["burst"])
        self.root = fixtures_root

    def complete_many(self, reqs: list[AIRequest]) -> dict:
        out: dict = {}
        for r in reqs:
            try:
                self.limiter.acquire()
                m = self.sdk.messages.create(**_params(r))
                resp = AIResponse(_text(m), m.usage.input_tokens, m.usage.output_tokens, r.model, self.mode, provider="claude")
                save_fixture(r, resp, "live", self.root)
                out[r.custom_id] = resp
            except Exception as exc:     # one bad call must not sink the bundle
                out[r.custom_id] = exc
        return out


class BatchClient:
    mode = "batch"

    def __init__(self, sdk=None, fixtures_root: Path = FIXTURES, poll_s: float | None = None):
        if sdk is None:
            import anthropic
            sdk = anthropic.Anthropic()
        self.sdk, self.root = sdk, fixtures_root
        self.poll_s = poll_s if poll_s is not None else rules()["ai"]["batch_poll_seconds"]

    def complete_many(self, reqs: list[AIRequest]) -> dict:
        if not reqs:
            return {}
        by_id = {r.custom_id: r for r in reqs}
        raw = self.root / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        with open(raw / f"batch_{int(time.time())}.jsonl", "w") as f:      # the JSONL that was submitted
            for r in reqs:
                f.write(json.dumps({"custom_id": r.custom_id, "params": {**_params(r), "messages": "<omitted>"}}) + "\n")
        batch = self.sdk.messages.batches.create(
            requests=[{"custom_id": r.custom_id, "params": _params(r)} for r in reqs])
        while batch.processing_status != "ended":
            time.sleep(self.poll_s)
            batch = self.sdk.messages.batches.retrieve(batch.id)
        out: dict = {cid: RuntimeError("no result") for cid in by_id}
        for item in self.sdk.messages.batches.results(batch.id):          # order is NOT guaranteed
            r = by_id.get(item.custom_id)
            if r is None:
                continue
            if item.result.type == "succeeded":
                m = item.result.message
                resp = AIResponse(_text(m), m.usage.input_tokens, m.usage.output_tokens, r.model, self.mode, provider="claude")
                save_fixture(r, resp, "batch", self.root)
                out[item.custom_id] = resp
            else:
                out[item.custom_id] = RuntimeError(f"batch result {item.result.type}")
        return out


def provider_name() -> str:
    """AI_PROVIDER=claude|recorded. Older setups only set AI_MODE; 'recorded' there still means the recorded provider."""
    explicit = settings().ai_provider
    if explicit:
        return explicit
    return "recorded" if settings().ai_mode == "recorded" else "claude"


def get_client(mode: str | None = None):
    """The one entry point. claude -> live (or batch) Claude behind the budget guard; recorded -> fixtures."""
    if mode == "recorded" or (mode is None and provider_name() == "recorded"):
        return RecordedClient()
    from mindmap.ai.budget import BudgetedClient
    m = mode or (settings().ai_mode if settings().ai_mode in ("live", "batch") else "live")
    return BudgetedClient(LiveClient() if m == "live" else BatchClient())
