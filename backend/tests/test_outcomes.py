import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import memory.outcomes as outcomes  # noqa: E402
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


def mark(lead_id, status="sent", **extra):
    return client.post(f"/api/leads/{lead_id}/outcome", json={"status": status, **extra})


def test_marking_sent_creates_a_row_with_a_snapshot_and_timestamps():
    lead_id = make_lead(draft="Subject: Old")
    r = mark(lead_id)
    assert r.status_code == 200
    body = r.json()
    assert body["lead_id"] == lead_id
    assert body["status"] == "sent"
    assert body["sent_at"] and body["updated_at"]
    assert [(o["lead_id"], o["email_draft"]) for o in outcomes.list_outcomes()] == [(lead_id, "Subject: Old")]


def test_the_snapshot_is_not_changed_by_later_edits_or_status_changes():
    lead_id = make_lead(draft="Subject: Old")
    mark(lead_id, "sent")
    store.update_lead(lead_id, email_draft="Subject: New")
    mark(lead_id, "replied")
    assert outcomes.list_outcomes()[0]["email_draft"] == "Subject: Old"


def test_changing_status_keeps_the_original_sent_time(monkeypatch):
    times = iter(["2026-01-01 00:00:00", "2026-01-02 00:00:00"])
    monkeypatch.setattr(outcomes, "_now", lambda: next(times))
    lead_id = make_lead()
    first = mark(lead_id, "sent").json()
    second = mark(lead_id, "replied").json()
    assert second["status"] == "replied"
    assert second["sent_at"] == first["sent_at"] == "2026-01-01 00:00:00"
    assert second["updated_at"] == "2026-01-02 00:00:00"
    assert len(outcomes.list_outcomes()) == 1


def test_status_is_case_insensitive():
    assert mark(make_lead(), "REPLIED").json()["status"] == "replied"


@pytest.mark.parametrize("bad", ["", "sent!", "done"])
def test_invalid_statuses_are_rejected_and_nothing_is_stored(bad):
    lead_id = make_lead()
    assert mark(lead_id, bad).status_code == 400
    assert outcomes.get_outcome(lead_id) is None


def test_a_missing_status_is_a_validation_error():
    lead_id = make_lead()
    assert client.post(f"/api/leads/{lead_id}/outcome", json={"note": "x"}).status_code == 422


def test_the_note_is_trimmed():
    lead_id = make_lead()
    assert mark(lead_id, "sent", note="  Called back  ").json()["note"] == "Called back"


def test_leaving_the_note_out_keeps_it_and_a_blank_note_clears_it():
    lead_id = make_lead()
    mark(lead_id, "sent", note="Follow up Friday")
    assert mark(lead_id, "replied").json()["note"] == "Follow up Friday"
    assert mark(lead_id, "meeting", note="   ").json()["note"] is None


def test_an_overlong_note_is_rejected_and_the_limit_itself_is_allowed():
    lead_id = make_lead()
    assert mark(lead_id, "sent", note="x" * 501).status_code == 400
    assert mark(lead_id, "sent", note="x" * 500).status_code == 200


def test_an_unknown_lead_is_a_404():
    assert mark(999).status_code == 404


def test_reading_before_marking_gives_null():
    r = client.get(f"/api/leads/{make_lead()}/outcome")
    assert r.status_code == 200
    assert r.json() is None


def test_reading_returns_the_current_status():
    lead_id = make_lead()
    mark(lead_id, "no_reply")
    assert client.get(f"/api/leads/{lead_id}/outcome").json()["status"] == "no_reply"


def test_outcomes_are_per_lead():
    a = make_lead("https://www.linkedin.com/in/a/")
    b = make_lead("https://www.linkedin.com/in/b/")
    mark(a)
    assert client.get(f"/api/leads/{b}/outcome").json() is None


def test_deleting_an_outcome_removes_it():
    lead_id = make_lead()
    mark(lead_id)
    assert client.delete(f"/api/leads/{lead_id}/outcome").json() == {"deleted": True}
    assert client.get(f"/api/leads/{lead_id}/outcome").json() is None


def test_deleting_when_there_is_nothing_reports_false():
    assert client.delete(f"/api/leads/{make_lead()}/outcome").json() == {"deleted": False}


def test_the_summary_on_an_empty_database():
    assert client.get("/api/outcomes/summary").json() == {
        "total_sent": 0, "awaiting": 0, "replied": 0, "meeting": 0, "no_reply": 0,
        "reply_rate": None, "meeting_rate": None, "sample_is_small": True,
    }


def test_the_summary_counts_statuses_and_computes_rates():
    for i, status in enumerate(["sent", "replied", "meeting", "no_reply"]):
        mark(make_lead(f"https://www.linkedin.com/in/p{i}/"), status)
    assert client.get("/api/outcomes/summary").json() == {
        "total_sent": 4, "awaiting": 1, "replied": 1, "meeting": 1, "no_reply": 1,
        "reply_rate": 0.5, "meeting_rate": 0.25, "sample_is_small": True,
    }


def test_the_sample_stops_being_small_at_twenty_sent_emails():
    for i in range(20):
        outcomes.save_outcome(make_lead(f"https://www.linkedin.com/in/q{i}/"), "sent")
    assert client.get("/api/outcomes/summary").json()["sample_is_small"] is False


def test_the_table_is_created_on_first_use():
    def tables():
        con = sqlite3.connect(store.DB_PATH)
        try:
            return {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()

    assert "lead_outcomes" not in tables()
    assert outcomes.get_outcome(1) is None
    assert "lead_outcomes" in tables()