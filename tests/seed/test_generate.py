import hashlib
import json
import statistics
from pathlib import Path

from seed.generate import build


def _digest(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def test_generation_is_deterministic(tmp_path):
    build(tmp_path / "a")
    build(tmp_path / "b")
    assert _digest(tmp_path / "a") == _digest(tmp_path / "b")


def test_q14_story_att_8812(tmp_path):
    ref = build(tmp_path)
    q14 = next(q for q in ref["questions"] if q["test_id"] == "GT1" and q["question_id"] == "Q14")
    ids = [a["approach_id"] for a in q14["approaches"]]
    assert ids == ["Q14_A1", "Q14_A2", "Q14_A3", "Q14_OTHER"]
    assert q14["approaches"][0]["label"] == "king's property"
    assert len(q14["approaches"][0]["reference_steps"]) == 3
    truth = json.loads((tmp_path / "truth" / "persona_truth.json").read_text())["att_8812"]["questions"]["Q14"]
    assert truth["approach_id"] == "Q14_A2" and truth["correct"] is True
    # 8.5 minutes slower than the class median of king's-property solvers
    assert truth["time_s"] - ref["q14_class_a1_median_s"]["GT1"] == 510


def test_events_are_ordered_and_unique(tmp_path):
    build(tmp_path)
    for f in (tmp_path / "telemetry" / "personas").glob("*.jsonl"):
        ev = [json.loads(l) for l in f.read_text().splitlines()]
        assert [e["seq_no"] for e in ev] == list(range(1, len(ev) + 1))
        assert len({e["event_id"] for e in ev}) == len(ev)
        monos = [e["mono_ms"] for e in ev]
        assert monos == sorted(monos)
        assert ev[0]["type"] == "attempt_started" and ev[-1]["type"] in ("attempt_submitted", "connection_restored")
