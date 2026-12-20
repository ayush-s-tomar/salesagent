import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from agent.llm import DailyQuotaExceededError  # noqa: E402
from run_log import RunLog, _slug  # noqa: E402

URL = "https://www.linkedin.com/in/jane-doe/"


@pytest.fixture(autouse=True)
def reset_limiter():
    main._rate_limit_store.clear()
    yield
    main._rate_limit_store.clear()


def run_lines(out):
    return [json.loads(l) for l in out.splitlines() if l.startswith('{"event": "agent_run"')]


def post(monkeypatch, fake):
    monkeypatch.setattr(main, "run_agent", fake)
    return TestClient(main.app).post("/api/agent/run", json={"linkedin_url": URL})


def test_slug_drops_query_and_trailing_slash():
    assert _slug("https://www.linkedin.com/in/jane-doe/") == "jane-doe"
    assert _slug("https://linkedin.com/in/jane-doe?x=1") == "jane-doe"
    assert _slug(None) == ""


def test_events_set_the_flags():
    run = RunLog(URL)
    run.add({"step": "email", "status": "running", "msg": "No usable draft or no research text, using fallback template"})
    run.add({"step": "research", "status": "done", "msg": "Profile found (limited public data)"})
    run.add({"step": "complete", "status": "done", "msg": "ok", "data": {"score": 42.0}})
    s = run.summary()
    assert s["fallback_email"] is True
    assert s["limited_profile"] is True
    assert s["score"] == 42.0


def test_finish_prints_one_json_line(capsys):
    RunLog(URL).finish()
    logs = run_lines(capsys.readouterr().out)
    assert len(logs) == 1
    assert logs[0]["outcome"] == "ok"
    assert "duration_s" in logs[0]


def test_finish_is_idempotent(capsys):
    run = RunLog(URL)
    run.finish()
    run.finish()
    assert len(run_lines(capsys.readouterr().out)) == 1


def test_unserializable_values_do_not_break_logging(capsys):
    run = RunLog(URL)
    run.score = object()
    run.finish()
    assert len(run_lines(capsys.readouterr().out)) == 1


def test_endpoint_logs_a_successful_run_without_the_email_text(monkeypatch, capsys):
    async def fake(**kwargs):
        yield {"step": "research", "status": "done", "msg": "Profile found (limited public data)"}
        yield {"step": "email", "status": "done", "msg": "Email drafted (fallback template)"}
        yield {"step": "complete", "status": "done", "msg": "ok", "data": {"score": 8.0, "email": "Subject: secret body"}}

    r = post(monkeypatch, fake)
    assert r.status_code == 200
    out = capsys.readouterr().out
    logs = run_lines(out)
    assert len(logs) == 1
    assert logs[0]["outcome"] == "ok"
    assert logs[0]["profile"] == "jane-doe"
    assert logs[0]["fallback_email"] is True
    assert logs[0]["limited_profile"] is True
    assert logs[0]["score"] == 8.0
    assert "secret body" not in out


def test_endpoint_logs_a_quota_failure(monkeypatch, capsys):
    async def fake(**kwargs):
        raise DailyQuotaExceededError(120, Exception("limit"))
        yield  # makes this an async generator

    r = post(monkeypatch, fake)
    assert "[DONE]" in r.text
    logs = run_lines(capsys.readouterr().out)
    assert [l["outcome"] for l in logs] == ["quota"]


def test_endpoint_logs_an_error_by_class_name_only(monkeypatch, capsys):
    async def fake(**kwargs):
        yield {"step": "research", "status": "done", "msg": "Found: Jane Doe"}
        raise RuntimeError("boom with details")

    r = post(monkeypatch, fake)
    assert "[DONE]" in r.text
    out = capsys.readouterr().out
    logs = run_lines(out)
    assert logs[0]["outcome"] == "error"
    assert logs[0]["error"] == "RuntimeError"
    assert "boom with details" not in out