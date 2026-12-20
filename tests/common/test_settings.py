import os

from mindmap.common import settings


def test_dotenv_is_loaded_but_never_overrides_the_environment(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("# comment\nMM_TEST_A=from_file\nMM_TEST_B=from_file\nMM_TEST_EMPTY=\n\nbad line\n")
    monkeypatch.setenv("MM_TEST_B", "from_shell")
    monkeypatch.delenv("MM_TEST_A", raising=False)
    monkeypatch.delenv("MM_TEST_EMPTY", raising=False)
    got = settings.load_dotenv(f)
    assert got == {"MM_TEST_A": "from_file"}
    assert os.environ["MM_TEST_B"] == "from_shell" and "MM_TEST_EMPTY" not in os.environ
    monkeypatch.delenv("MM_TEST_A", raising=False)


def test_rules_file_has_every_section_the_code_reads():
    r = settings.rules()
    for section in ("ingestion", "photos", "triage", "approach_timing", "ai", "time_sinks", "profile", "traits",
                    "strategy", "tokens", "cards", "stats"):
        assert section in r, section
