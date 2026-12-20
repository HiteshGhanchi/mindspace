"""M4: provider choice, budget guard, fallbacks, request settings, per-visitor limits."""
import json
from types import SimpleNamespace

import pytest

from mindmap.ai import budget, limits
from mindmap.ai.client import AIRequest, AIResponse, LiveClient, RecordedClient, _params, fixture_path


def req(model="claude-haiku-5-5", ptype="ruling", subject="att_x:Q1"):
    return AIRequest(ptype, subject, model, "SYS", "USER", [], 200)


class FakeLive:
    mode = "live"
    def __init__(self, fail=False): self.calls, self.fail = 0, fail
    def complete_many(self, reqs):
        self.calls += len(reqs)
        return {r.custom_id: (RuntimeError("credit balance too low") if self.fail else
                              AIResponse('{"ok": 1}', 1000, 200, r.model, "live", provider="claude")) for r in reqs}


@pytest.fixture
def recorded(tmp_path):
    r = req()
    p = fixture_path(r, tmp_path); p.parent.mkdir(parents=True); p.write_text(json.dumps({"response": {"from": "fixture"}}))
    return RecordedClient(tmp_path)


def guard(monkeypatch, spent, cap, live, recorded):
    monkeypatch.setattr(budget, "spent_today", lambda: spent)
    monkeypatch.setattr(budget, "daily_budget", lambda: cap)
    return budget.BudgetedClient(live, recorded)


def test_under_budget_calls_claude(monkeypatch, recorded):
    live = FakeLive()
    out = guard(monkeypatch, 0.0, 0.25, live, recorded).complete_many([req()])
    r = next(iter(out.values()))
    assert live.calls == 1 and r.provider == "claude" and r.notice is None


def test_over_budget_switches_to_recorded_with_notice_and_never_calls_claude(monkeypatch, recorded):
    live = FakeLive()
    out = guard(monkeypatch, 0.25, 0.25, live, recorded).complete_many([req()])
    r = next(iter(out.values()))
    assert live.calls == 0 and r.provider == "recorded" and r.mode == "recorded"
    assert r.notice == "Live AI budget for today is used; showing recorded results."
    assert json.loads(r.text) == {"from": "fixture"}


def test_a_call_that_would_cross_the_cap_is_not_made(monkeypatch, recorded):
    live = FakeLive()
    c = guard(monkeypatch, 0.2499, 0.25, live, recorded)
    assert budget.estimate(req(), "live") > 0.0001
    out = c.complete_many([req()])
    assert live.calls == 0 and next(iter(out.values())).notice


def test_provider_error_falls_back_to_recorded(monkeypatch, recorded):
    live = FakeLive(fail=True)
    r = next(iter(guard(monkeypatch, 0.0, 0.25, live, recorded).complete_many([req()]).values()))
    assert r.provider == "recorded" and "unavailable" in r.notice


def test_missing_fixture_stays_an_error_so_the_pipeline_can_use_its_template(monkeypatch, tmp_path):
    out = guard(monkeypatch, 0.25, 0.25, FakeLive(), RecordedClient(tmp_path)).complete_many([req()])
    assert isinstance(next(iter(out.values())), Exception)


def test_request_settings_per_model():
    h, s = _params(req("claude-haiku-5-5", "ruling")), _params(req("claude-sonnet-5-5", "insight"))
    assert "temperature" not in h and "temperature" not in s
    assert h["thinking"] == {"type": "disabled"} and h["output_config"] == {"effort": "medium"}
    assert s["thinking"] == {"type": "between_tools"} and s["output_config"] == {"effort": "low"}


def test_live_client_sends_those_settings():
    seen = []
    msg = SimpleNamespace(content=[SimpleNamespace(type="text", text="{}")], usage=SimpleNamespace(input_tokens=1, output_tokens=1))
    sdk = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: seen.append(kw) or msg))
    LiveClient(sdk=sdk, limiter=SimpleNamespace(acquire=lambda: None)).complete_many([req()])
    assert seen[0]["thinking"] == {"type": "disabled"} and "temperature" not in seen[0]


def test_provider_selection(monkeypatch):
    from mindmap.ai import client
    from mindmap.common import settings as st
    for prov, mode, want in [("recorded", "live", "recorded"), ("claude", "recorded", "claude"), ("", "recorded", "recorded"), ("", "live", "claude")]:
        monkeypatch.setattr(client, "settings", lambda p=prov, m=mode: SimpleNamespace(ai_provider=p, ai_mode=m))
        assert client.provider_name() == want
    monkeypatch.setattr(client, "settings", lambda: SimpleNamespace(ai_provider="recorded", ai_mode="live"))
    assert isinstance(client.get_client(), RecordedClient)


@pytest.fixture
def pg():
    import psycopg
    from mindmap.common import db
    try:
        db.connect().close()
    except (psycopg.OperationalError, RuntimeError):
        pytest.skip("local Postgres not running")


def test_per_visitor_daily_limit(pg):
    who = limits.visitor(f"test-ip-{__import__('time').time()}")
    cap = 3
    for i in range(cap):
        assert limits.consume("analysis", who) == cap - i - 1
    with pytest.raises(limits.LimitReached):
        limits.consume("analysis", who)
    with pytest.raises(limits.LimitReached):                       # refused calls are not counted: still exactly at the cap
        limits.consume("analysis", who)
    assert limits.visitor("1.2.3.4") != "1.2.3.4" and len(limits.visitor("1.2.3.4")) == 16


def test_ledger_records_provider(pg):
    from mindmap.ai import ledger
    from mindmap.common import db
    with db.connect() as con:
        ledger.record(con, subject="t:provider", test_id=None, prompt_type="ruling", model="claude-haiku-5-5", mode="live",
                      input_tokens=100, output_tokens=10)
        ledger.record(con, subject="t:provider", test_id=None, prompt_type="ruling", model="claude-haiku-5-5", mode="recorded",
                      input_tokens=100, output_tokens=10, provider="recorded")
        got = [r[0] for r in con.execute("SELECT provider FROM token_ledger WHERE subject='t:provider' ORDER BY id")]
        con.execute("DELETE FROM token_ledger WHERE subject='t:provider'")
        con.commit()
    assert got == ["claude", "recorded"]


def test_an_unwritable_fixture_folder_never_loses_a_paid_for_reply(tmp_path):
    """On Lambda /var/task is read-only: saving the replay fixture failed and was reported as a failed AI call."""
    import os
    ro = tmp_path / "ro"; ro.mkdir(); os.chmod(ro, 0o500)
    try:
        msg = SimpleNamespace(content=[SimpleNamespace(type="text", text='{"ok": 1}')], usage=SimpleNamespace(input_tokens=7, output_tokens=3))
        sdk = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: msg))
        r = req()
        out = LiveClient(sdk=sdk, limiter=SimpleNamespace(acquire=lambda: None), fixtures_root=ro / "sub").complete_many([r])[r.custom_id]
        assert not isinstance(out, Exception) and out.input_tokens == 7 and out.provider == "claude"
    finally:
        os.chmod(ro, 0o700)
