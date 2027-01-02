import io
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from evals import summarize_run as sr  # noqa: E402


def result(case_id, ok=True, group="well_known", error=None, reasoning="", scores=(4, 4, 4), latency=12.5, lead=75.0):
    judge = {"overall_pass": ok, "reasoning": reasoning}
    for key, value in zip(sr.SCORE_KEYS, scores):
        judge[key] = value
    return {"id": case_id, "group": group, "latency_sec": latency, "lead_score": lead, "error": error, "judge": judge}


def run(results, **summary):
    base = {"total_cases": len(results), "passed": sum(1 for r in results if r["judge"]["overall_pass"]),
            "avg_quality_score": 4.0, "avg_latency_sec": 12.5, "error_count": 0}
    base.update(summary)
    return {"summary": base, "results": results}


def write(folder, name, data):
    (folder / name).write_text(json.dumps(data), encoding="utf-8")


def test_the_newest_run_log_is_chosen(tmp_path):
    write(tmp_path, "run_20261101_020000.json", {})
    write(tmp_path, "run_20261102_010000.json", {})
    write(tmp_path, "other.json", {})
    assert sr.latest_run(tmp_path).name == "run_20261102_010000.json"


def test_no_run_log_gives_none(tmp_path):
    assert sr.latest_run(tmp_path) is None


def test_the_summary_reports_counts_groups_and_the_judge():
    data = run(
        [result("eval_001"), result("eval_002", ok=False, group="no_data", reasoning="Invented a company")],
        by_group={"well_known": {"passed": 1, "total": 1}, "no_data": {"passed": 0, "total": 1}},
        judge_model="llama-3.3-70b-versatile", judge_independent=True,
    )
    text = sr.render(data, "run_1.json")
    assert "**1 of 2**" in text
    assert "well_known 1/1, no_data 0/1" in text
    assert "`llama-3.3-70b-versatile` (independent of the generator)" in text
    assert "| eval_001 | well_known | PASS | 4.0/5 | 12.5s | 75.0 |" in text
    assert "| eval_002 | no_data | FAIL |" in text


def test_the_judge_line_says_when_it_is_the_same_model_family():
    text = sr.render(run([result("a")], judge_model="openai/gpt-oss-20b", judge_independent=False))
    assert "same model family as the generator" in text


def test_an_older_summary_without_the_newer_fields_still_renders():
    text = sr.render({"summary": {"total_cases": 1, "passed": 1}, "results": [result("a")]})
    assert "Judge model" not in text
    assert "By group" not in text
    assert "**1 of 1**" in text


def test_only_failing_cases_are_explained_and_long_reasons_are_cut():
    data = run([result("ok_case"), result("bad_case", ok=False, reasoning="x" * 500)])
    text = sr.render(data)
    why = text.split("### Why cases did not pass")[1]
    assert "`bad_case`" in why
    assert "ok_case" not in why
    assert "..." in why
    assert "x" * 300 not in why


def test_an_agent_error_is_shown_as_an_error_with_its_message():
    data = run([result("a", ok=False, error="Daily quota used up")], error_count=1)
    text = sr.render(data)
    assert "| a | well_known | ERROR |" in text
    assert "Daily quota used up" in text


def test_pipes_and_newlines_cannot_break_the_table():
    data = run([result("a", ok=False, reasoning="left | right\nnext line")])
    why = sr.render(data).split("### Why cases did not pass")[1]
    assert "left \\| right next line" in why


def test_missing_scores_show_a_dash():
    data = run([{"id": "a", "judge": {"overall_pass": True}}])
    assert "| a | - | PASS | - | - | - |" in sr.render(data)


def test_main_succeeds_for_a_clean_run(tmp_path):
    write(tmp_path, "run_1.json", run([result("a")]))
    out = io.StringIO()
    assert sr.main(tmp_path, out) == 0
    assert "**1 of 1**" in out.getvalue()


def test_failing_cases_alone_do_not_fail_the_job(tmp_path):
    write(tmp_path, "run_1.json", run([result("a", ok=False)]))
    assert sr.main(tmp_path, io.StringIO()) == 0


def test_agent_errors_fail_the_job(tmp_path):
    write(tmp_path, "run_1.json", run([result("a", ok=False, error="boom")], error_count=1))
    assert sr.main(tmp_path, io.StringIO()) == 1


def test_errors_are_counted_from_the_results_when_the_summary_lacks_the_count(tmp_path):
    data = run([result("a", ok=False, error="boom")])
    del data["summary"]["error_count"]
    write(tmp_path, "run_1.json", data)
    assert sr.main(tmp_path, io.StringIO()) == 1


def test_a_missing_run_log_fails_the_job_with_a_message(tmp_path):
    out = io.StringIO()
    assert sr.main(tmp_path, out) == 1
    assert "No run log" in out.getvalue()


def test_an_unreadable_run_log_fails_the_job(tmp_path):
    (tmp_path / "run_1.json").write_text("{not json", encoding="utf-8")
    out = io.StringIO()
    assert sr.main(tmp_path, out) == 1
    assert "could not be read" in out.getvalue()