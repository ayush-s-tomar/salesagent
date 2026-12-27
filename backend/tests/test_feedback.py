import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import memory.feedback as feedback  # noqa: E402
import memory.store as store  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "test.db"))
    store.init_db()


def make_lead(url="https://www.linkedin.com/in/example/", draft="Subject: Old"):
    return store.save_lead({
        "name": "Example Person", "title": "CEO", "company": "Example Co", "location": "",
        "linkedin_url": url, "score": 90, "email_draft": draft, "stage": "Lead",
    })


def rate(lead_id, rating="up", reason=None):
    body = {"rating": rating}
    if reason is not None:
        body["reason"] = reason
    return client.post(f"/api/leads/{lead_id}/feedback", json=body)


def test_rating_a_lead_up():
    lead_id = make_lead()
    r = rate(lead_id, "up", "Specific and short")
    assert r.status_code == 200
    body = r.json()
    assert body["lead_id"] == lead_id
    assert body["rating"] == "up"
    assert body["reason"] == "Specific and short"
    assert body["created_at"] and body["updated_at"]


def test_a_rating_keeps_a_snapshot_of_the_saved_draft():
    lead_id = make_lead(draft="Subject: Old")
    rate(lead_id, "down", "Generic")
    store.update_lead(lead_id, email_draft="Subject: New")
    rows = feedback.list_feedback()
    assert [(r["lead_id"], r["rating"], r["email_draft"]) for r in rows] == [(lead_id, "down", "Subject: Old")]


def test_changing_a_rating_updates_the_same_row():
    lead_id = make_lead()
    first = rate(lead_id, "up", "Nice").json()
    second = rate(lead_id, "down", "Actually generic").json()
    assert second["rating"] == "down"
    assert second["reason"] == "Actually generic"
    assert second["created_at"] == first["created_at"]
    assert len(feedback.list_feedback()) == 1


def test_rating_is_case_insensitive():
    assert rate(make_lead(), "UP").json()["rating"] == "up"


@pytest.mark.parametrize("bad", ["", "meh", "5"])
def test_invalid_ratings_are_rejected(bad):
    lead_id = make_lead()
    assert rate(lead_id, bad).status_code == 400
    assert feedback.get_feedback(lead_id) is None


def test_a_missing_rating_is_a_validation_error():
    lead_id = make_lead()
    assert client.post(f"/api/leads/{lead_id}/feedback", json={"reason": "x"}).status_code == 422


def test_the_reason_is_trimmed_and_a_blank_reason_is_stored_as_none():
    lead_id = make_lead()
    assert rate(lead_id, "up", "  Too generic  ").json()["reason"] == "Too generic"
    assert rate(lead_id, "up", "   ").json()["reason"] is None


def test_an_overlong_reason_is_rejected_and_the_limit_itself_is_allowed():
    lead_id = make_lead()
    assert rate(lead_id, "up", "x" * 501).status_code == 400
    assert rate(lead_id, "up", "x" * 500).status_code == 200


def test_an_unknown_lead_is_a_404():
    assert rate(999, "up").status_code == 404


def test_reading_before_any_rating_gives_null():
    r = client.get(f"/api/leads/{make_lead()}/feedback")
    assert r.status_code == 200
    assert r.json() is None


def test_reading_returns_the_current_rating():
    lead_id = make_lead()
    rate(lead_id, "down", "Too long")
    body = client.get(f"/api/leads/{lead_id}/feedback").json()
    assert (body["rating"], body["reason"]) == ("down", "Too long")


def test_ratings_are_per_lead():
    a = make_lead("https://www.linkedin.com/in/a/")
    b = make_lead("https://www.linkedin.com/in/b/")
    rate(a, "up")
    assert client.get(f"/api/leads/{b}/feedback").json() is None


def test_summary_counts_ratings_and_reasons():
    ids = [make_lead(f"https://www.linkedin.com/in/p{i}/") for i in range(3)]
    rate(ids[0], "up", "Good hook")
    rate(ids[1], "up")
    rate(ids[2], "down")
    assert client.get("/api/feedback/summary").json() == {"total": 3, "up": 2, "down": 1, "with_reason": 1}


def test_summary_on_an_empty_database():
    assert client.get("/api/feedback/summary").json() == {"total": 0, "up": 0, "down": 0, "with_reason": 0}


def test_the_table_is_created_on_first_use():
    def tables():
        con = sqlite3.connect(store.DB_PATH)
        try:
            return {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()

    assert "email_feedback" not in tables()
    assert feedback.get_feedback(1) is None
    assert "email_feedback" in tables()