import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

ROOT = Path(__file__).resolve().parents[2]


def test_the_api_reports_the_release_version():
    from main import app

    assert app.version == "1.1.0"


def test_the_changelog_has_both_release_headings():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## v1.1.0" in text
    assert "## v1.0.0" in text


def test_no_changelog_section_is_empty():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    release = text.split("## v1.1.0", 1)[1].split("## v1.0.0", 1)[0]
    sections = release.split("\n### ")[1:]
    assert sections, "the v1.1.0 release lists nothing"
    for section in sections:
        assert "\n- " in section, section


def test_the_scoring_trace_no_longer_claims_machine_learning():
    source = (ROOT / "backend" / "agent" / "graph.py").read_text(encoding="utf-8")
    assert "Scoring lead with ML model" not in source