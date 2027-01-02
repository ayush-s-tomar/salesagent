import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / ".github" / "workflows" / "evals.yml").read_text(encoding="utf-8")
ENV_LINE = re.compile(r"^\s*[A-Z_]+:\s*\$\{\{\s*inputs\.\w+\s*\}\}\s*$")


def test_it_can_only_be_started_by_hand():
    assert "workflow_dispatch:" in TEXT
    for trigger in ("pull_request", "pull_request_target", "push:", "schedule:", "workflow_run"):
        assert trigger not in TEXT, trigger


def test_inputs_reach_the_shell_only_through_environment_variables():
    lines = [line for line in TEXT.splitlines() if "${{ inputs." in line or "${{inputs." in line]
    assert lines, "no workflow inputs are used"
    for line in lines:
        assert ENV_LINE.match(line), f"an input is used outside an env assignment: {line!r}"


def test_only_the_two_api_keys_are_used_as_secrets():
    assert set(re.findall(r"secrets\.(\w+)", TEXT)) == {"GROQ_API_KEY", "TAVILY_API_KEY"}


def test_the_production_database_is_never_touched():
    assert "DATABASE_URL" not in TEXT


def test_runs_are_limited_in_time_and_to_one_at_a_time():
    assert re.search(r"timeout-minutes:\s*\d+", TEXT)
    assert "concurrency:" in TEXT
    assert "cancel-in-progress: false" in TEXT


def test_the_token_is_read_only():
    assert re.search(r"permissions:\s*\n\s+contents:\s*read", TEXT)


def test_the_summary_and_the_logs_are_kept_even_when_the_run_fails():
    for step in ("Summarise the run", "Upload run logs"):
        block = TEXT.split(f"- name: {step}")[1].split("- name:")[0]
        assert "if: always()" in block, step


def test_an_empty_judge_variable_is_dropped_before_the_run():
    assert "unset GROQ_JUDGE_MODEL" in TEXT