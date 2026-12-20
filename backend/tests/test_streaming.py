import asyncio
import inspect
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import agent.graph as ag  # noqa: E402
import main  # noqa: E402

URL = "https://www.linkedin.com/in/jane-doe/"

START = {
    "research": "Researching lead from LinkedIn...",
    "score": "Scoring lead with ML model...",
    "email": "Drafting personalized cold email...",
    "save": "Saving to CRM pipeline...",
}


class FakeGraph:
    """Stands in for the compiled graph: yields node updates the way graph.stream does."""

    def __init__(self, updates, gate=None, fail_after=None):
        self.updates = updates
        self.gate = gate
        self.fail_after = fail_after
        self.released = None

    def stream(self, state, stream_mode=None):
        assert stream_mode == "updates"
        for i, update in enumerate(self.updates):
            yield update
            if self.gate is not None and i == 0:
                self.released = self.gate.wait(timeout=5)
            if self.fail_after is not None and i + 1 == self.fail_after:
                raise RuntimeError("boom")


class SharedTraceGraph:
    """Like the real nodes: one trace list that later nodes keep appending to."""

    def stream(self, state, stream_mode=None):
        trace = [
            {"step": "research", "status": "running", "msg": START["research"]},
            {"step": "research", "status": "done", "msg": "Found: Jane Doe"},
        ]
        yield {"research": {"trace": trace, "profile": {"name": "Jane Doe"}}}
        trace.append({"step": "score", "status": "running", "msg": START["score"]})
        trace.append({"step": "score", "status": "done", "msg": "Lead score: 90/100"})
        yield {"score": {"trace": trace, "lead_score": 90.0}}


def full_updates(extra_email_event=None):
    trace = []

    def step(name, done_msg, middle=None, **fields):
        trace.append({"step": name, "status": "running", "msg": START[name]})
        if middle:
            trace.append(middle)
        trace.append({"step": name, "status": "done", "msg": done_msg})
        return {name: {"trace": list(trace), **fields}}

    return [
        step("research", "Found: Jane Doe at Acme", profile={"name": "Jane Doe"}),
        step("score", "Lead score: 90/100", lead_score=90.0, score_reasons=["Company identified"]),
        step("email", "Personalized email drafted", middle=extra_email_event, email_draft="Subject: Hi"),
        step("save", "Added to pipeline. Follow-up: 2026-11-20", deal_id=1, followup_date="2026-11-20"),
    ]


async def _collect():
    events = []
    async for event in ag.run_agent(linkedin_url=URL):
        events.append(event)
    return events


def collect():
    return asyncio.run(_collect())


@pytest.fixture(autouse=True)
def reset_limiter():
    main._rate_limit_store.clear()
    yield
    main._rate_limit_store.clear()


def test_events_arrive_in_order_without_duplicate_start_events(monkeypatch):
    monkeypatch.setattr(ag, "graph", FakeGraph(full_updates()))
    events = collect()
    assert [(e["step"], e["status"]) for e in events] == [
        ("research", "running"), ("research", "done"),
        ("score", "running"), ("score", "done"),
        ("email", "running"), ("email", "done"),
        ("save", "running"), ("save", "done"),
        ("complete", "done"),
    ]


def test_a_shared_trace_list_does_not_cause_duplicate_or_early_events(monkeypatch):
    monkeypatch.setattr(ag, "graph", SharedTraceGraph())
    events = collect()
    keys = [(e["step"], e["status"], e.get("msg")) for e in events]
    assert len(keys) == len(set(keys))
    assert keys[:4] == [
        ("research", "running", START["research"]),
        ("research", "done", "Found: Jane Doe"),
        ("score", "running", START["score"]),
        ("score", "done", "Lead score: 90/100"),
    ]


def test_complete_event_is_built_from_the_final_state(monkeypatch):
    monkeypatch.setattr(ag, "graph", FakeGraph(full_updates()))
    assert collect()[-1]["data"] == {
        "profile": {"name": "Jane Doe"},
        "score": 90.0,
        "score_reasons": ["Company identified"],
        "email": "Subject: Hi",
        "deal_id": 1,
        "followup": "2026-11-20",
    }


def test_extra_running_events_from_a_node_are_kept(monkeypatch):
    retry = {"step": "email", "status": "running", "msg": "Draft violated rules, retrying: ['x']"}
    monkeypatch.setattr(ag, "graph", FakeGraph(full_updates(extra_email_event=retry)))
    messages = [e["msg"] for e in collect()]
    assert "Draft violated rules, retrying: ['x']" in messages


def test_events_are_delivered_while_the_graph_is_still_running(monkeypatch):
    gate = threading.Event()
    fake = FakeGraph(full_updates(), gate=gate)
    monkeypatch.setattr(ag, "graph", fake)

    async def consume():
        events = []
        async for event in ag.run_agent(linkedin_url=URL):
            events.append(event)
            if event["step"] == "research" and event["status"] == "done":
                gate.set()  # only reached if the event arrived before the graph finished
        return events

    events = asyncio.run(consume())
    assert fake.released is True
    assert events[-1]["step"] == "complete"


def test_a_graph_error_is_raised_after_the_events_already_produced(monkeypatch):
    monkeypatch.setattr(ag, "graph", FakeGraph(full_updates(), fail_after=1))
    events = []
    error = None

    async def consume():
        nonlocal error
        try:
            async for event in ag.run_agent(linkedin_url=URL):
                events.append(event)
        except Exception as exc:
            error = exc

    asyncio.run(consume())
    assert isinstance(error, RuntimeError)
    steps = [(e["step"], e["status"]) for e in events]
    assert ("research", "done") in steps
    assert not any(e["step"] == "complete" for e in events)


@pytest.mark.parametrize("fn,step", [
    (ag.node_research, "research"),
    (ag.node_score, "score"),
    (ag.node_email, "email"),
    (ag.node_save, "save"),
])
def test_start_messages_match_the_node_functions(fn, step):
    assert ag._STEP_START[step] in inspect.getsource(fn)


def test_stream_response_disables_proxy_buffering(monkeypatch):
    monkeypatch.setattr(ag, "graph", FakeGraph(full_updates()))
    r = TestClient(main.app).post("/api/agent/run", json={"linkedin_url": URL})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["x-accel-buffering"] == "no"
    assert r.text.rstrip().endswith("data: [DONE]")


def test_endpoint_reports_a_mid_run_failure_and_still_ends_the_stream(monkeypatch):
    monkeypatch.setattr(ag, "graph", FakeGraph(full_updates(), fail_after=1))
    r = TestClient(main.app).post("/api/agent/run", json={"linkedin_url": URL})
    assert '"step": "error"' in r.text
    assert "boom" in r.text
    assert r.text.rstrip().endswith("data: [DONE]")