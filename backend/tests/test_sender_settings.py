import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import agent.graph as ag  # noqa: E402
import main  # noqa: E402
from agent.state import AgentState  # noqa: E402
from sender_settings import MAX_NAME, MAX_PRODUCT, clean_sender  # noqa: E402

URL = "https://www.linkedin.com/in/jane-doe/"
GOOD = "Subject: Acme raised funding\n\nJane, Acme raised funding.\n\nBest,\nAyush"
client = TestClient(main.app)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv("SENDER_NAME", raising=False)
    monkeypatch.delenv("SENDER_PRODUCT", raising=False)
    main._rate_limit_store.clear()
    usage = getattr(main, "daily_usage", None)
    if usage is not None:
        usage.reset()
    yield
    main._rate_limit_store.clear()
    if usage is not None:
        usage.reset()


# ---------- cleaning ----------

def test_a_name_becomes_one_clean_line():
    assert clean_sender("  Ayush \n Tomar\t", None) == {"name": "Ayush Tomar"}


def test_brackets_are_removed_so_a_placeholder_cannot_be_typed_in():
    assert clean_sender("[Your Name]", "an <b>invoicing</b> {tool}") == {
        "name": "Your Name",
        "product": "an binvoicing/b tool",
    }


def test_invisible_characters_are_removed_without_splitting_a_word():
    assert clean_sender("A\u200bB", None) == {"name": "AB"}


def test_lengths_are_capped():
    cleaned = clean_sender("x" * 500, "y" * 500)
    assert len(cleaned["name"]) == MAX_NAME
    assert len(cleaned["product"]) == MAX_PRODUCT


@pytest.mark.parametrize("value", [None, "", "   ", "\n\t", "[]", 5, ["x"]])
def test_unusable_values_are_dropped(value):
    assert clean_sender(value, value) == {}


def test_each_field_is_dropped_on_its_own():
    assert clean_sender("Ayush", "  ") == {"name": "Ayush"}
    assert clean_sender("", "an invoicing tool") == {"product": "an invoicing tool"}


# ---------- the endpoint ----------

def post(monkeypatch, body):
    seen = []

    async def fake(**kwargs):
        seen.append(kwargs)
        yield {"step": "complete", "status": "done", "msg": "ok", "data": {}}

    monkeypatch.setattr(main, "run_agent", fake)
    main._rate_limit_store.clear()
    return client.post("/api/agent/run", json={"linkedin_url": URL, **body}), seen


def test_the_endpoint_cleans_the_sender_and_passes_it_on(monkeypatch):
    r, seen = post(monkeypatch, {"sender_name": "  Ayush\nTomar ", "sender_product": "an [invoicing] tool"})
    assert r.status_code == 200
    assert seen[0]["sender"] == {"name": "Ayush Tomar", "product": "an invoicing tool"}


def test_no_sender_fields_means_an_empty_sender(monkeypatch):
    r, seen = post(monkeypatch, {})
    assert r.status_code == 200
    assert seen[0]["sender"] == {}


def test_blank_sender_fields_are_treated_as_missing(monkeypatch):
    _, seen = post(monkeypatch, {"sender_name": "   ", "sender_product": ""})
    assert seen[0]["sender"] == {}


def test_an_oversized_field_is_rejected_before_the_agent_runs(monkeypatch):
    r, seen = post(monkeypatch, {"sender_name": "x" * 1001})
    assert r.status_code == 422
    assert seen == []


# ---------- the agent ----------

def email_state(sender=None):
    state = {
        "profile": {"name": "Jane Doe", "title": "CEO", "company": "Acme"},
        "company_news": "Acme raised funding.",
        "job_postings": None,
        "tech_stack": None,
        "trace": [],
    }
    if sender is not None:
        state["sender"] = sender
    return state


def capture_prompts(monkeypatch, reply=GOOD):
    prompts = []

    def fake_chat(messages, system=None):
        prompts.append(messages[0]["content"])
        return reply

    monkeypatch.setattr(ag, "chat", fake_chat)
    return prompts


def test_the_state_declares_the_sender_field():
    assert "sender" in AgentState.__annotations__


def test_the_prompt_uses_the_browser_settings(monkeypatch):
    prompts = capture_prompts(monkeypatch)
    ag.node_email(email_state({"name": "Ayush Tomar", "product": "an invoicing tool for freelancers"}))
    assert "Sign off with exactly this name: Ayush Tomar" in prompts[0]
    assert "described ONLY as: an invoicing tool for freelancers" in prompts[0]


def test_the_environment_defaults_are_used_when_the_browser_sends_nothing(monkeypatch):
    monkeypatch.setenv("SENDER_NAME", "Env Sender")
    monkeypatch.setenv("SENDER_PRODUCT", "an env product")
    prompts = capture_prompts(monkeypatch)
    ag.node_email(email_state())
    assert "Sign off with exactly this name: Env Sender" in prompts[0]
    assert "described ONLY as: an env product" in prompts[0]


def test_each_setting_falls_back_on_its_own(monkeypatch):
    monkeypatch.setenv("SENDER_NAME", "Env Sender")
    prompts = capture_prompts(monkeypatch)
    ag.node_email(email_state({"product": "an invoicing tool"}))
    assert "Sign off with exactly this name: Env Sender" in prompts[0]
    assert "described ONLY as: an invoicing tool" in prompts[0]
    ag.node_email(email_state({"name": "Ayush"}))
    assert "Sign off with exactly this name: Ayush" in prompts[1]
    assert "software that helps sales teams turn research signals" in prompts[1]


def test_the_fallback_email_describes_the_custom_product(monkeypatch):
    capture_prompts(monkeypatch, reply="")
    out = ag.node_email(email_state({"name": "Ayush Tomar", "product": "an invoicing tool."}))
    assert "We offer an invoicing tool." in out["email_draft"]
    assert ".." not in out["email_draft"]
    assert out["email_draft"].rstrip().endswith("Best,\nAyush Tomar")
    assert "sales teams" not in out["email_draft"]


def test_the_default_fallback_email_is_unchanged(monkeypatch):
    capture_prompts(monkeypatch, reply="")
    out = ag.node_email(email_state())
    assert "We help sales teams turn signals like this into prioritized, personalized outreach. Would a 15-minute call on Tuesday work?" in out["email_draft"]


def test_the_fallback_function_keeps_its_old_call_shape():
    old_style = ag._fallback_email("Jane", "Acme", "Acme raised funding.", "Sender")
    assert "We help sales teams" in old_style
    assert "We offer" not in old_style


class FakeGraph:
    """Records the state it was started with. Works for both ways run_agent can drive a graph."""

    def __init__(self):
        self.seen = None
        self.state = {
            "trace": [],
            "profile": {"name": "Jane Doe"},
            "lead_score": 1.0,
            "email_draft": "Subject: Hi",
            "deal_id": 1,
            "followup_date": "2026-11-20",
        }

    def invoke(self, initial):
        self.seen = initial
        return self.state

    def stream(self, initial, stream_mode=None):
        self.seen = initial
        yield {"save": self.state}


def run_agent_with(monkeypatch, **kwargs):
    fake = FakeGraph()
    monkeypatch.setattr(ag, "graph", fake)

    async def collect():
        return [e async for e in ag.run_agent(linkedin_url=URL, **kwargs)]

    asyncio.run(collect())
    return fake.seen


def test_run_agent_puts_the_sender_in_the_starting_state(monkeypatch):
    seen = run_agent_with(monkeypatch, sender={"name": "Ayush", "product": "an invoicing tool"})
    assert seen["sender"] == {"name": "Ayush", "product": "an invoicing tool"}


def test_run_agent_defaults_to_an_empty_sender(monkeypatch):
    assert run_agent_with(monkeypatch)["sender"] == {}