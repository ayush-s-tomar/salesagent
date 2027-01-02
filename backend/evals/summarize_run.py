"""Turn the newest eval run log into a Markdown summary (for the GitHub Actions job summary).

Usage, from backend/:  python -m evals.summarize_run >> "$GITHUB_STEP_SUMMARY"

Exit code 1 when there is no run log or any case hit an agent error, so a run that never
produced results is not shown as a success. Failing cases are not an error: the evals report
results, they do not gate anything.
"""
import json
import statistics
import sys
from pathlib import Path

RUNS_DIR = Path(__file__).parent / "runs"
REASON_CHARS = 200
SCORE_KEYS = ("personalization_score", "correctness_score", "structure_score")


def latest_run(runs_dir=None):
    folder = Path(runs_dir) if runs_dir else RUNS_DIR
    files = sorted(folder.glob("run_*.json"))
    return files[-1] if files else None


def _cell(value):
    """One line of text that cannot break a Markdown table."""
    text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def _quality(judge):
    scores = [judge.get(k) for k in SCORE_KEYS if isinstance(judge.get(k), (int, float))]
    return statistics.mean(scores) if scores else None


def _result_label(result):
    if result.get("error"):
        return "ERROR"
    return "PASS" if (result.get("judge") or {}).get("overall_pass") else "FAIL"


def render(data, name=""):
    summary = data.get("summary") or {}
    results = data.get("results") or []
    total = summary.get("total_cases", len(results))
    passed = summary.get("passed", sum(1 for r in results if (r.get("judge") or {}).get("overall_pass")))

    lines = ["## Eval run" + (f" ({_cell(name)})" if name else ""), ""]
    lines.append(f"- Cases passed: **{passed} of {total}**")
    if summary.get("avg_quality_score") is not None:
        lines.append(f"- Average quality: {summary['avg_quality_score']}/5")
    if summary.get("avg_latency_sec") is not None:
        lines.append(f"- Average latency: {summary['avg_latency_sec']}s")
    errors = summary.get("error_count", sum(1 for r in results if r.get("error")))
    lines.append(f"- Agent errors: {errors}")
    groups = summary.get("by_group") or {}
    if groups:
        lines.append("- By group: " + ", ".join(f"{g} {c.get('passed', 0)}/{c.get('total', 0)}" for g, c in groups.items()))
    if summary.get("judge_model"):
        note = "independent of the generator" if summary.get("judge_independent") else "same model family as the generator"
        lines.append(f"- Judge model: `{_cell(summary['judge_model'])}` ({note})")

    lines += ["", "| Case | Group | Result | Quality | Latency | Lead score |", "|---|---|---|---|---|---|"]
    for r in results:
        quality = _quality(r.get("judge") or {})
        score = r.get("lead_score")
        lines.append("| {} | {} | {} | {} | {} | {} |".format(
            _cell(r.get("id")),
            _cell(r.get("group") or "-"),
            _result_label(r),
            "-" if quality is None else f"{quality:.1f}/5",
            "-" if r.get("latency_sec") is None else f"{r['latency_sec']}s",
            "-" if score is None else _cell(score),
        ))

    failing = [r for r in results if _result_label(r) != "PASS"]
    if failing:
        lines += ["", "### Why cases did not pass", ""]
        for r in failing:
            judge = r.get("judge") or {}
            reason = r.get("error") or judge.get("reasoning") or "no reason recorded"
            if len(reason) > REASON_CHARS:
                reason = reason[:REASON_CHARS].rstrip() + "..."
            lines.append(f"- `{_cell(r.get('id'))}`: {_cell(reason)}")

    lines += ["", "_Scored by an LLM judge plus objective checks. Read this as a regression check on a small set, not a benchmark._"]
    return "\n".join(lines)


def main(runs_dir=None, out=None):
    out = out or sys.stdout
    path = latest_run(runs_dir)
    if path is None:
        print("## Eval run\n\nNo run log was produced. Check the 'Run evals' step.", file=out)
        return 1
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(f"## Eval run\n\nThe run log {path.name} could not be read.", file=out)
        return 1
    print(render(data, path.name), file=out)
    results = data.get("results") or []
    errors = (data.get("summary") or {}).get("error_count")
    if errors is None:
        errors = sum(1 for r in results if r.get("error"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())