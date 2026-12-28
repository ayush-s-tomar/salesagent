"""Docs-versus-code consistency checks.

The README makes claims that can go stale without anything failing: endpoints, links,
anchors and code pointers. These tests read the README and check each claim against the
repository, so a rename or a removed feature that leaves the docs wrong turns CI red.
They are about the README only. They say nothing about whether the app works.
"""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import pytest  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
README = (ROOT / "README.md").read_text(encoding="utf-8")
FENCE = "`" * 3

# Routes the app serves on purpose but the README does not list.
UNDOCUMENTED_ON_PURPOSE = {("GET", "/api/deals/stages")}


def strip_fences(text):
    return re.sub(FENCE + r".*?" + FENCE, "", text, flags=re.S)


PROSE = strip_fences(README)


def normalize(path):
    """/api/leads/{lead_id}/ and /api/leads/{id} compare equal."""
    return re.sub(r"\{[^}]+\}", "{}", path).rstrip("/")


def readme_endpoints(text):
    pattern = r"^\|\s*(GET|POST|PUT|PATCH|DELETE)\s*\|\s*`([^`]+)`"
    return {(m.group(1), normalize(m.group(2))) for m in re.finditer(pattern, text, re.M)}


def app_endpoints():
    from main import app

    found = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api"):
            continue
        for method in (getattr(route, "methods", None) or set()) - {"HEAD", "OPTIONS"}:
            found.add((method, normalize(path)))
    return found


def slug(heading):
    """GitHub's anchor for a heading: lowercase, punctuation dropped, spaces to hyphens."""
    text = heading.strip().lower().replace("`", "")
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def defines(source, name):
    pattern = rf"^\s*(?:async\s+def|def|class)\s+{re.escape(name)}\b|^{re.escape(name)}\s*[=:]"
    return re.search(pattern, source, re.M) is not None


# ---------- the checkers themselves ----------

def test_slug_matches_how_github_builds_anchors():
    assert slug("Try It in 60 Seconds") == "try-it-in-60-seconds"
    assert slug("Reliability Notes") == "reliability-notes"
    assert slug("SalesAgent \u2014 Autonomous B2B Sales Agent") == "salesagent--autonomous-b2b-sales-agent"
    assert slug("The `run` command") == "the-run-command"


def test_the_endpoint_parser_reads_a_table_row():
    sample = "| GET | `/api/leads/{id}` | Lead detail |\n| post | `/x` | ignored: lowercase |\n"
    assert readme_endpoints(sample) == {("GET", "/api/leads/{}")}


def test_paths_compare_without_parameter_names_or_trailing_slashes():
    assert normalize("/api/leads/{lead_id}") == normalize("/api/leads/{id}")
    assert normalize("/api/leads/") == "/api/leads"


def test_defines_finds_functions_classes_and_assignments():
    source = "def alpha():\n    pass\n\nasync def beta():\n    pass\n\nclass Gamma:\n    pass\n\nDELTA = 1\n"
    assert all(defines(source, n) for n in ("alpha", "beta", "Gamma", "DELTA"))
    assert not defines(source, "missing")


# ---------- the README against the repository ----------

def test_code_fences_are_balanced():
    fences = [line for line in README.splitlines() if line.lstrip().startswith(FENCE)]
    assert len(fences) % 2 == 0, "the README has an unclosed code fence, which breaks rendering below it"


def test_every_endpoint_in_the_readme_exists():
    documented = readme_endpoints(PROSE)
    assert len(documented) >= 5, "the API table was not found: did its format change?"
    missing = sorted(documented - app_endpoints())
    assert not missing, f"documented but not served by the app: {missing}"


def test_every_api_route_is_documented():
    undocumented = sorted(app_endpoints() - readme_endpoints(PROSE) - UNDOCUMENTED_ON_PURPOSE)
    assert not undocumented, f"served by the app but missing from the README API table: {undocumented}"


def test_internal_anchor_links_resolve():
    headings = {slug(h) for h in re.findall(r"^#{1,6}\s+(.+?)\s*$", PROSE, re.M)}
    anchors = re.findall(r"\]\(#([^)\s]+)\)", PROSE)
    assert len(anchors) >= 5, "no anchor links found: did the Jump-to line change?"
    broken = sorted({a for a in anchors if a not in headings})
    assert not broken, f"anchor links with no matching heading: {broken}"


def test_relative_links_point_to_files_that_exist():
    targets = re.findall(r"!?\[[^\]]*\]\(([^)\s]+)\)", PROSE)
    relative = [t for t in targets if "://" not in t and not t.startswith(("#", "mailto:"))]
    assert len(relative) >= 2, "no relative links found: did the README change shape?"
    missing = sorted({t for t in relative if not (ROOT / t.split("#")[0].split("?")[0]).exists()})
    assert not missing, f"links to files that do not exist: {missing}"


def test_code_pointers_name_real_files_and_symbols():
    pointers = re.findall(r"`([\w./]+\.py)::(\w+)`", PROSE)
    assert len(pointers) >= 3, "no file.py::symbol pointers found: did the README change shape?"
    problems = []
    for path, symbol in sorted(set(pointers)):
        file = BACKEND / path
        if not file.exists():
            problems.append(f"{path} does not exist")
        elif not defines(file.read_text(encoding="utf-8"), symbol):
            problems.append(f"{path} does not define {symbol}")
    assert not problems, problems


@pytest.mark.parametrize("relative", ["backend/.env.example", "frontend/.env.example"])
def test_the_env_example_files_that_run_locally_tells_you_to_copy_exist(relative):
    assert (ROOT / relative).exists(), f"{relative} is missing, so the 'Run locally' steps would fail"