import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import pytest  # noqa: E402

import evals.judge as judge  # noqa: E402
import evals.run_evals as run_evals  # noqa: E402

GOLDEN = Path(__file__).resolve().parent.parent / "evals" / "golden_set.json"
CASES = json.loads(GOLDEN.read_text())

JUDGE_LOW = json.dumps({
    "personalization_score": 2, "correctness_score": 3, "structure_score": 4,
    "criteria_results": {"mentions_company": False, "has_specific_hook": False},
    "reasoning": "generic",
})
PLAIN_EMAIL = "Subject: Quick question for your team\n\nHi there,\n\nQuick question.\n\nBest,\nSender"


def fake_client(content, seen=None):
    def create(**kw):
        if seen is not None:
            seen.append(kw)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def case(**criteria):
    base = {"min_score": 0, "must_mention_company": False, "must_have_specific_hook": False, "max_word_count": 160}
    base.update(criteria)
    return {"id": "t", "notes": "", "criteria": base}


def agent(company="", email=PLAIN_EMAIL):
    return {"profile": {"name": "A", "company": company}, "score": 5, "email": email}


# ---------- golden set ----------

def test_golden_set_has_twelve_cases_in_known_groups():
    assert len(CASES) >= 12
    assert {c["group"] for c in CASES} == {"well_known", "no_data", "ambiguous"}


def test_ids_are_unique_and_well_formed():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r"eval_\d{3}", i) for i in ids)
    assert {"eval_001", "eval_002", "eval_003"} <= set(ids)


def test_urls_are_profile_urls():
    for c in CASES:
        assert re.fullmatch(r"https://linkedin\.com/in/[\w%-]+", c["linkedin_url"]), c["id"]


def test_no_data_cases_require_an_empty_company_and_the_plain_greeting():
    group = [c for c in CASES if c["group"] == "no_data"]
    assert len(group) >= 5
    for c in group:
        crit = c["criteria"]
        assert crit["company_must_be_empty"] is True
        assert "hi there" in crit["must_contain"]
        assert crit["must_mention_company"] is False


def test_every_case_limits_length_and_placeholders():
    for c in CASES:
        assert c["criteria"]["max_word_count"] <= 160
        assert "[Your Name]" in c["criteria"]["must_not_contain"]


# ---------- new objective checks ----------

def test_an_invented_company_fails_a_no_data_case(monkeypatch):
    monkeypatch.setattr(judge, "client", fake_client(JUDGE_LOW))
    result = judge.judge_output(agent(company="Evil Corp"), case(company_must_be_empty=True))
    assert result["criteria_results"]["company_check_ok"] is False
    assert result["overall_pass"] is False


def test_an_empty_company_passes_a_no_data_case(monkeypatch):
    monkeypatch.setattr(judge, "client", fake_client(JUDGE_LOW))
    result = judge.judge_output(agent(), case(company_must_be_empty=True))
    assert result["overall_pass"] is True


def test_required_text_is_checked_case_insensitively(monkeypatch):
    monkeypatch.setattr(judge, "client", fake_client(JUDGE_LOW))
    assert judge.judge_output(agent(), case(must_contain=["HI THERE"]))["overall_pass"] is True


def test_missing_required_text_fails_and_is_reported(monkeypatch):
    monkeypatch.setattr(judge, "client", fake_client(JUDGE_LOW))
    result = judge.judge_output(agent(email="Subject: Hi\n\nHello Jane,\n\nBest,\nSender"), case(must_contain=["hi there"]))
    assert result["missing_required"] == ["hi there"]
    assert result["overall_pass"] is False


def test_cases_without_the_new_keys_behave_as_before(monkeypatch):
    monkeypatch.setattr(judge, "client", fake_client(JUDGE_LOW))
    assert judge.judge_output(agent(company="Acme"), case())["overall_pass"] is True


# ---------- judge model ----------

def test_reasoning_effort_is_sent_only_to_gpt_oss_models(monkeypatch):
    seen = []
    monkeypatch.setattr(judge, "client", fake_client(JUDGE_LOW, seen))
    monkeypatch.setattr(judge, "JUDGE_MODEL", "openai/gpt-oss-20b")
    judge.judge_output(agent(), case())
    assert seen[-1]["extra_body"] == {"reasoning_effort": "low"}
    monkeypatch.setattr(judge, "JUDGE_MODEL", "llama-3.3-70b-versatile")
    judge.judge_output(agent(), case())
    assert "extra_body" not in seen[-1]
    assert seen[-1]["model"] == "llama-3.3-70b-versatile"


def test_judge_independence(monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(judge, "JUDGE_MODEL", "openai/gpt-oss-20b")
    assert judge.judge_is_independent() is False
    monkeypatch.setattr(judge, "JUDGE_MODEL", "llama-3.3-70b-versatile")
    assert judge.judge_is_independent() is True


# ---------- command-line selection and summary ----------

SAMPLE = [
    {"id": "a", "group": "well_known"},
    {"id": "b", "group": "no_data"},
    {"id": "c", "group": "no_data"},
    {"id": "d", "group": "ambiguous"},
]


def test_select_with_no_options_returns_everything():
    assert [c["id"] for c in run_evals.select_cases(SAMPLE, [])] == ["a", "b", "c", "d"]


def test_select_only_by_id():
    assert [c["id"] for c in run_evals.select_cases(SAMPLE, ["--only", "b,d"])] == ["b", "d"]


def test_select_group_and_limit():
    assert [c["id"] for c in run_evals.select_cases(SAMPLE, ["--group", "no_data"])] == ["b", "c"]
    assert [c["id"] for c in run_evals.select_cases(SAMPLE, ["--limit", "2"])] == ["a", "b"]
    assert [c["id"] for c in run_evals.select_cases(SAMPLE, ["--group", "no_data", "--limit", "1"])] == ["b"]


@pytest.mark.parametrize("argv", [
    ["--only", "nope"], ["--only"], ["--group", "missing"], ["--limit", "x"], ["--limit"],
])
def test_bad_options_exit_with_a_message(argv):
    with pytest.raises(SystemExit):
        run_evals.select_cases(SAMPLE, argv)


def test_summary_breaks_results_down_by_group():
    def res(group, ok):
        return {"id": group, "group": group, "latency_sec": 1.0, "error": None,
                "judge": {"overall_pass": ok, "personalization_score": 3, "correctness_score": 3, "structure_score": 3}}

    summary = run_evals.build_summary([res("no_data", True), res("no_data", False), res("well_known", True)])
    assert summary["by_group"] == {"no_data": {"passed": 1, "total": 2}, "well_known": {"passed": 1, "total": 1}}
    assert "judge_model" in summary and "judge_independent" in summary