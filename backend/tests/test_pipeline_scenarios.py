"""Offline pipeline scenarios.

Each scenario in fixtures/pipeline_scenarios.json runs the real pipeline (research,
scoring, drafting, validation, fallback, saving) against scripted search and model
responses. Nothing here touches the network, and outbound connections are blocked.
These tests check the wiring and the guardrails. They do not measure the quality of
real model output.
"""
import asyncio
import importlib.util
import json
import os
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import pytest  # noqa: E402

import agent.graph as graph  # noqa: E402
import agent.llm as llm  # noqa: E402
import agent.tools as tools  # noqa: E402
import memory.store as store  # noqa: E402
import ml.scorer as scorer  # noqa: E402

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "pipeline_scenarios.json"
FIXTURES = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_LOCAL = {"127.0.0.1", "::1", "localhost", "0.0.0.0"}


def _is_local(sock, address):
    if getattr(sock, "family", None) == getattr(socket, "AF_UNIX", -1):
        return True
    host = address[0] if isinstance(address, tuple) else address
    return host in _LOCAL


@pytest.fixture(autouse=True)
def no_outbound_network(monkeypatch):
    """Only loopback connections (which asyncio uses internally) are allowed."""

    def guarded_connect(self, address):
        if not _is_local(self, address):
            raise RuntimeError(f"network access attempted in an offline test: {address!r}")
        return _real_connect(self, address)

    def guarded_connect_ex(self, address):
        if not _is_local(self, address):
            raise RuntimeError(f"network access attempted in an offline test: {address!r}")
        return _real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)


def response(content=None, tool_calls=None):
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeTavily:
    """Answers profile searches (by order) and news, jobs and tech searches (by query)."""

    def __init__(self, fx):
        self.fx = fx
        self.calls = []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        query = kwargs.get("query", "")
        if kwargs.get("include_domains"):
            texts = self.fx.get("profile_search") or []
            index = sum(1 for c in self.calls if c.get("include_domains")) - 1
            text = texts[min(index, len(texts) - 1)] if texts else ""
            return {"results": [{"content": text}] if text else []}
        if self.fx.get("search_error"):
            raise RuntimeError("search is down")
        if "latest news" in query:
            text = self.fx.get("news", "")
        elif "hiring" in query:
            text = self.fx.get("jobs", "")
        elif "tech stack" in query:
            text = self.fx.get("tech", "")
        else:
            text = ""
        return {"results": [{"content": text}] if text else []}


class ScriptedLLM:
    """The tool-calling model and the email-writing model, both scripted."""

    def __init__(self, fx):
        model = fx.get("model") or {}
        guess = model.get("company_guess")
        self.turns = [[("scrape_linkedin_profile", {"linkedin_url": fx["url"]})]]
        if guess:
            self.turns.append([
                (name, {"company_name": guess})
                for name in ("search_company_news", "analyze_job_postings", "find_tech_stack")
            ])
        self.replies = list(model.get("email_replies", []))
        self.prompts = []
        self._n = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        if kwargs.get("tools"):
            if self.turns:
                calls = []
                for name, args in self.turns.pop(0):
                    self._n += 1
                    calls.append(SimpleNamespace(
                        id=f"call_{self._n}",
                        function=SimpleNamespace(name=name, arguments=json.dumps(args)),
                    ))
                return response(tool_calls=calls)
            return response(content="done")
        self.prompts.append(kwargs["messages"][-1]["content"])
        if not self.replies:
            raise AssertionError("the model was called but no reply was scripted for it")
        return response(content=self.replies.pop(0))


class ScriptedExtraction:
    """The profile-extraction model: one scripted JSON answer per call."""

    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.requested = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.requested += 1
        if self.requested > len(self.payloads):
            raise AssertionError("more profile extractions were requested than scripted")
        return response(content=json.dumps(self.payloads[self.requested - 1]))


async def _collect(url):
    events = []
    async for event in graph.run_agent(linkedin_url=url):
        events.append(event)
    return events


def run_scenario(fx, monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("PROXYCURL_API_KEY", raising=False)
    monkeypatch.setenv("SENDER_NAME", "Test Sender")
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "scenario.db"))
    store.init_db()
    monkeypatch.setattr(scorer, "MODEL_PATH", tmp_path / "model.pkl")
    monkeypatch.setattr(scorer, "SCALER_PATH", tmp_path / "scaler.pkl")

    tavily = FakeTavily(fx)
    scripted_llm = ScriptedLLM(fx)
    extraction = ScriptedExtraction(fx["extractions"])
    monkeypatch.setattr(tools, "_tavily", lambda: tavily)
    monkeypatch.setattr(tools, "_groq", lambda: extraction)
    monkeypatch.setattr(llm, "_get_client", lambda: scripted_llm)

    events = asyncio.run(_collect(fx["url"]))
    return events, tavily, scripted_llm, extraction


def check(fx, events, tavily, scripted_llm, extraction):
    expect = fx["expect"]
    errors = [e for e in events if e["step"] == "error"]
    assert not errors, errors
    final = events[-1]
    assert final["step"] == "complete"
    data = final["data"]
    profile = data["profile"] or {}
    email = data["email"] or ""
    low = email.lower()
    msgs = [str(e.get("msg") or "") for e in events]
    reasons = data.get("score_reasons") or []

    # Rules that hold for every scenario.
    assert email.strip(), "the email must never be blank"
    assert len(email.split()) <= graph.MAX_EMAIL_WORDS
    for placeholder in graph.FORBIDDEN_PLACEHOLDERS:
        assert placeholder.lower() not in low
    leads = store.get_all_leads()
    assert len(leads) == 1 and len(store.get_all_deals()) == 1
    assert leads[0]["email_draft"] == email
    assert extraction.requested == len(fx["extractions"])
    used_fallback = "Email drafted (fallback template)" in msgs
    used_model = "Personalized email drafted" in msgs
    assert used_fallback != used_model, msgs

    # Rules specific to this scenario.
    if "company" in expect:
        assert profile.get("company") == expect["company"]
    if "title" in expect:
        assert profile.get("title") == expect["title"]
    if "fallback" in expect:
        assert used_fallback is expect["fallback"], msgs
    if "model_calls" in expect:
        assert len(scripted_llm.prompts) == expect["model_calls"]
    if "linkedin_searches" in expect:
        assert sum(1 for c in tavily.calls if c.get("include_domains")) == expect["linkedin_searches"]
    for text in expect.get("email_contains", []):
        assert text.lower() in low, f"expected {text!r} in the email:\n{email}"
    for text in expect.get("email_not_contains", []):
        assert text.lower() not in low, f"did not expect {text!r} in the email:\n{email}"
    for text in expect.get("trace_contains", []):
        assert any(text.lower() in m.lower() for m in msgs), (text, msgs)
    for text in expect.get("score_reasons_contain", []):
        assert text in reasons, (text, reasons)
    for text in expect.get("score_reasons_exclude", []):
        assert text not in reasons, (text, reasons)
    for text in expect.get("prompt_not_contains", []):
        for prompt in scripted_llm.prompts:
            assert text.lower() not in prompt.lower()


@pytest.mark.parametrize("fx", FIXTURES, ids=[f["id"] for f in FIXTURES])
def test_pipeline_scenario(fx, monkeypatch, tmp_path):
    required = fx.get("requires")
    if required and importlib.util.find_spec(required) is None:
        pytest.skip(f"{required} is not in this codebase yet")
    check(fx, *run_scenario(fx, monkeypatch, tmp_path))


def test_scenario_ids_are_unique_and_complete():
    ids = [f["id"] for f in FIXTURES]
    assert len(ids) == len(set(ids))
    for fx in FIXTURES:
        for key in ("id", "description", "url", "extractions", "model", "expect"):
            assert key in fx, (fx.get("id"), key)
    assert {
        "happy_path",
        "thin_profile_does_not_invent_a_company",
        "wrong_person_then_retry",
        "empty_model_output_falls_back",
    } <= set(ids)


def test_outbound_network_is_blocked():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(RuntimeError, match="offline test"):
            s.connect(("93.184.216.34", 80))
    finally:
        s.close()