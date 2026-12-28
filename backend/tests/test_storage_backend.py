import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import memory.store as store  # noqa: E402
from main import app  # noqa: E402


def test_to_pg_translates_placeholders_and_timestamps():
    sql = store._to_pg("UPDATE t SET a=:a, b=?, updated_at=CURRENT_TIMESTAMP WHERE id=?")
    assert "a=%(a)s" in sql
    assert "b=%s" in sql
    assert "WHERE id=%s" in sql
    assert "CURRENT_TIMESTAMP" not in sql
    assert "to_char(now()" in sql
    assert "HH24:MI:SS" in sql  # the time format must not be mistaken for a parameter


def test_storage_backend_defaults_to_sqlite():
    assert store.storage_backend() == "sqlite"


def test_storage_backend_is_postgres_when_configured(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pw@example.invalid/db")
    assert store.storage_backend() == "postgres"


def test_unreachable_postgres_falls_back_to_sqlite_without_leaking_the_password(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "fallback.db"))
    monkeypatch.setenv("DATABASE_URL", "postgresql://app:secretpw123@127.0.0.1:1/db")
    store.init_db()
    assert store.storage_backend() == "sqlite"
    out = capsys.readouterr().out
    assert "falling back to SQLite" in out
    assert "secretpw123" not in out
    lead_id = store.save_lead({
        "name": "Example Person", "title": "CEO", "company": "Example Co", "location": "",
        "linkedin_url": "https://www.linkedin.com/in/example/", "score": 90,
        "email_draft": "Subject: Hi", "stage": "Lead",
    })
    assert store.get_lead(lead_id)["name"] == "Example Person"


def test_numpy_scalars_become_python_values():
    assert type(store._plain(np.float64(2.5))) is float
    assert type(store._plain(np.int64(3))) is int
    assert store._plain("x") == "x"
    assert store._plain(None) is None
    assert store._plain(7) == 7


def test_redact_hides_the_password(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://app:hunter2pass@host/db")
    assert store._redact("login failed for hunter2pass") == "login failed for ***"


def test_health_reports_the_storage_backend():
    assert TestClient(app).get("/api/health").json()["storage"] == "sqlite"