"""Docs must not drift from the code: every table, make target and stage is documented; numbers match the proof file."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text()
SCHEMA = (ROOT / "docs" / "schema.md").read_text()


def migration_tables() -> set[str]:
    out = set()
    for f in sorted((ROOT / "db" / "migrations").glob("*.sql")):
        out |= set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", f.read_text()))
    return out


def test_every_table_is_in_schema_doc_and_readme():
    tables = migration_tables()
    assert len(tables) == 32
    for t in tables:
        assert f"`{t}`" in SCHEMA, f"{t} missing from docs/schema.md"
        assert f"`{t}`" in README, f"{t} missing from README"


def test_every_make_target_mentioned_in_readme_exists():
    makefile = (ROOT / "Makefile").read_text()
    targets = set(re.findall(r"^([a-z][a-z0-9-]*):", makefile, re.M))
    for t in set(re.findall(r"`make ([a-z0-9-]+)", README)):
        assert t in targets, f"README mentions `make {t}` which is not a Makefile target"


def test_readme_links_point_to_files_that_exist():
    from urllib.parse import unquote
    for link in re.findall(r"\]\(<?((?!http)[^)#>]+)>?\)", README):
        assert (ROOT / unquote(link)).exists(), link


def test_design_docs_are_linked_and_the_gap_table_covers_every_area():
    for name in ("system design", "AI blocks", "Scaling step by step"):
        assert (ROOT / "docs" / f"Student Mindmap \u00b7 {name}.md").exists(), name
        assert f"Student Mindmap \u00b7 {name}.md" in README
    assert "## What this demo covers of that design" in README and "## The system we want to build (the design)" in README
    for status in ("**Built**", "**Simplified**", "**Not built**"):
        assert status in README
    for area in ("Question context", "Close-out", "S4 ruling", "Layer 3 profile", "AI 3 strategy", "Bedrock batch", "Operations"):
        assert area in README, area


def test_token_numbers_in_docs_match_the_proof_file():
    p = ROOT / "docs" / "token_proof.json"
    if not p.exists():
        return
    proof = json.loads(p.read_text())
    budget = (ROOT / "docs" / "token-budget.md").read_text()
    s = proof["series"]
    for n in (1, 4, 7, 10):
        r = s[n - 1]
        assert f"{r['naive']:,}" in budget and f"{r['mindmap']:,}" in budget, n
    assert f"{proof['budget']['usd_5k_batch']}" in budget and f"{proof['budget']['usd_5k_live']}" in budget
    assert f"{proof['cumulative_naive_tokens']:,}" in budget
    assert f"{max(r['naive'] for r in s):,}" in README
    assert f"{min(r['mindmap'] for r in s):,}" in README and f"{max(r['mindmap'] for r in s):,}" in README


def test_architecture_doc_lists_every_stage():
    from mindmap.orchestrator.stages import STAGES
    arch = (ROOT / "docs" / "architecture-mapping.md").read_text()
    for token in ("S1", "S2", "S3", "S4", "S5", "S6", "Layer 2", "Layer 3", "KEDA", "Argo", "SQS", "Case A", "Case B"):
        assert token in arch, token
    assert len(STAGES) == 9


def test_readme_has_both_architecture_diagrams_and_the_eraser_link():
    assert README.count("```mermaid") == 3
    assert "app.eraser.io/workspace/Cj8s1Y1z0kkw9RTk84QT" in README
    for needle in ("S4 question ruling", "Argo Workflows", "KEDA", "Bedrock", "Upload-link API", "Layer 3 profile"):
        assert needle in README, needle
