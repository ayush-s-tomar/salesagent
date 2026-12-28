import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import agent.graph as graph  # noqa: E402
import main  # noqa: E402
import memory.store as store  # noqa: E402
from agent.state import AgentState  # noqa: E402
from visitor import owner_from_header  # noqa: E402

A = "a" * 32
B = "b" * 32
URL = "https://www.linkedin.com/in/example/"
client = TestClient(main.app)


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "test.db"))
    store.init_db()
    main._rate_limit_store.clear()
    yield
    main._rate_limit_store.clear()


def lead(url=URL, name="Example Person"):
    return {
        "name": name, "title": "CEO", "company": "Example Co", "location": "",
        "linkedin_url": url, "score": 90, "email_draft": "Subject: Hi", "stage": "Lead",
    }


def make(owner, url=URL, name="Example Person"):
    lead_id = store.save_lead(lead(url, name), owner=owner)
    deal_id = store.save_deal({"lead_id": lead_id, "title": f"{name} - Example Co", "stage": "Lead", "score": 90})
    return lead_id, deal_id


def hdr(owner):
    return {"X-Visitor-Id": owner}


# ---------- the visitor id ----------

@pytest.mark.parametrize("value", [None, "", "   "])
def test_a_missing_or_blank_header_is_the_anonymous_space(value):
    assert owner_from_header(value) == ""


def test_a_valid_id_is_returned_trimmed():
    assert owner_from_header(f"  {A}  ") == A


@pytest.mark.parametrize("value", ["short", "has space in it 1234567", "x" * 65, "bad!chars-bad!chars-1"])
def test_a_malformed_id_is_rejected(value):
    with pytest.raises(HTTPException) as exc:
        owner_from_header(value)
    assert exc.value.status_code == 400


def test_the_state_has_an_owner_field():
    assert "owner" in AgentState.__annotations__


# ---------- the store ----------

def test_the_same_url_can_belong_to_two_visitors():
    a, _ = make(A)
    b, _ = make(B)
    anon, _ = make("")
    assert len({a, b, anon}) == 3


def test_rerunning_the_same_profile_updates_the_same_lead_for_that_owner():
    first = store.save_lead(lead(), owner=A)
    second = store.save_lead(lead(name="Renamed"), owner=A)
    assert first == second
    assert [l["name"] for l in store.get_all_leads(A)] == ["Renamed"]


def test_listing_is_scoped_to_the_owner():
    make(A, name="Alice")
    make(B, url="https://www.linkedin.com/in/b/", name="Bob")
    assert [l["name"] for l in store.get_all_leads(A)] == ["Alice"]
    assert [l["name"] for l in store.get_all_leads(B)] == ["Bob"]
    assert store.get_all_leads() == []


def test_another_owner_cannot_read_a_lead():
    lead_id, _ = make(A)
    assert store.get_lead(lead_id, A)["name"] == "Example Person"
    assert store.get_lead(lead_id, B) == {}
    assert store.get_lead(lead_id) == {}


def test_another_owner_cannot_change_a_lead():
    lead_id, _ = make(A)
    store.update_lead(lead_id, owner=B, name="Hacked")
    assert store.get_lead(lead_id, A)["name"] == "Example Person"
    store.update_lead(lead_id, owner=A, name="Mine")
    assert store.get_lead(lead_id, A)["name"] == "Mine"


def test_deals_are_scoped_to_the_owner():
    make(A, name="Alice")
    make(B, url="https://www.linkedin.com/in/b/", name="Bob")
    assert [d["lead_name"] for d in store.get_all_deals(A)] == ["Alice"]
    assert [d["lead_name"] for d in store.get_all_deals(B)] == ["Bob"]
    assert store.get_all_deals() == []


def test_moving_a_deal_needs_the_owner():
    lead_id, deal_id = make(A)
    assert store.update_deal_stage(deal_id, "Qualified", B) is False
    assert store.get_all_deals(A)[0]["stage"] == "Lead"
    assert store.get_lead(lead_id, A)["stage"] == "Lead"
    assert store.update_deal_stage(deal_id, "Qualified", A) is True
    assert store.get_all_deals(A)[0]["stage"] == "Qualified"
    assert store.get_lead(lead_id, A)["stage"] == "Qualified"


def test_interactions_are_scoped_to_the_owner():
    lead_id, _ = make(A)
    store.log_interaction(lead_id, "email_edited", "text")
    assert len(store.get_interactions(lead_id, A)) == 1
    assert store.get_interactions(lead_id, B) == []


def test_the_owner_id_is_never_returned():
    lead_id, _ = make(A)
    assert "owner" not in store.get_lead(lead_id, A)
    assert "owner" not in store.get_all_leads(A)[0]


# ---------- the API ----------

def test_the_leads_list_is_scoped_by_header():
    make(A, name="Alice")
    assert [l["name"] for l in client.get("/api/leads/", headers=hdr(A)).json()] == ["Alice"]
    assert client.get("/api/leads/", headers=hdr(B)).json() == []
    assert client.get("/api/leads/").json() == []


def test_another_visitor_gets_a_404_for_a_lead_detail():
    lead_id, _ = make(A)
    assert client.get(f"/api/leads/{lead_id}", headers=hdr(A)).status_code == 200
    assert client.get(f"/api/leads/{lead_id}", headers=hdr(B)).status_code == 404
    assert client.get(f"/api/leads/{lead_id}").status_code == 404


def test_another_visitor_cannot_edit_a_draft():
    lead_id, _ = make(A)
    r = client.patch(f"/api/leads/{lead_id}", json={"email_draft": "Subject: Hacked"}, headers=hdr(B))
    assert r.status_code == 404
    assert store.get_lead(lead_id, A)["email_draft"] == "Subject: Hi"
    ok = client.patch(f"/api/leads/{lead_id}", json={"email_draft": "Subject: Mine"}, headers=hdr(A))
    assert ok.status_code == 200
    assert store.get_lead(lead_id, A)["email_draft"] == "Subject: Mine"


def test_the_csv_export_only_contains_the_visitors_own_leads():
    make(A, name="Alice")
    make(B, url="https://www.linkedin.com/in/b/", name="Bob")
    mine = client.get("/api/leads/export.csv", headers=hdr(A)).text
    assert "Alice" in mine and "Bob" not in mine


def test_the_pipeline_is_scoped_and_other_visitors_cannot_move_a_deal():
    _, deal_id = make(A)
    assert len(client.get("/api/deals/", headers=hdr(A)).json()) == 1
    assert client.get("/api/deals/", headers=hdr(B)).json() == []
    moved = client.patch(f"/api/deals/{deal_id}/stage", json={"stage": "Qualified"}, headers=hdr(B))
    assert moved.status_code == 404
    ok = client.patch(f"/api/deals/{deal_id}/stage", json={"stage": "Qualified"}, headers=hdr(A))
    assert ok.status_code == 200


def test_a_malformed_visitor_id_is_a_400():
    assert client.get("/api/leads/", headers=hdr("short")).status_code == 400


def test_an_agent_run_is_saved_under_the_visitor(monkeypatch):
    seen = []

    async def fake(**kwargs):
        seen.append(kwargs)
        yield {"step": "complete", "status": "done", "msg": "ok", "data": {}}

    monkeypatch.setattr(main, "run_agent", fake)
    assert client.post("/api/agent/run", json={"linkedin_url": URL}, headers=hdr(A)).status_code == 200
    main._rate_limit_store.clear()
    assert client.post("/api/agent/run", json={"linkedin_url": URL}).status_code == 200
    main._rate_limit_store.clear()
    assert client.post("/api/agent/run", json={"linkedin_url": URL}, headers=hdr("bad")).status_code == 400
    assert [k["owner"] for k in seen] == [A, ""]


def test_the_agent_saves_the_lead_and_deal_under_the_state_owner():
    state = {
        "owner": A,
        "profile": {"name": "Example Person", "title": "CEO", "company": "Example Co", "linkedin_url": URL},
        "lead_score": 50,
        "email_draft": "Subject: Hi",
        "trace": [],
    }
    graph.node_save(state)
    assert len(store.get_all_leads(A)) == 1
    assert len(store.get_all_deals(A)) == 1
    assert store.get_all_leads() == []
    assert store.get_all_deals() == []


# ---------- migration ----------

def test_a_legacy_database_is_migrated_and_keeps_its_rows(tmp_path, monkeypatch):
    path = str(tmp_path / "legacy.db")
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, title TEXT, company TEXT,
            location TEXT, linkedin_url TEXT UNIQUE, email TEXT, score REAL DEFAULT 0,
            email_draft TEXT, stage TEXT DEFAULT 'Lead',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE deals (
            id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER REFERENCES leads(id), title TEXT,
            stage TEXT DEFAULT 'Lead', score REAL DEFAULT 0, value REAL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO leads (name, linkedin_url) VALUES ('Old Lead', 'https://www.linkedin.com/in/old/');
        INSERT INTO deals (lead_id, title) VALUES (1, 'Old Lead - ');
        """
    )
    con.commit()
    con.close()
    monkeypatch.setattr(store, "DB_PATH", path)
    store.init_db()
    store.init_db()  # running it twice must be safe
    assert [l["name"] for l in store.get_all_leads()] == ["Old Lead"]
    assert [d["title"] for d in store.get_all_deals()] == ["Old Lead - "]
    other = store.save_lead(lead("https://www.linkedin.com/in/old/", "Other"), owner=A)
    assert other != store.get_all_leads()[0]["id"]