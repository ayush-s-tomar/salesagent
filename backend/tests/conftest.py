import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest  # noqa: E402

import memory.store as store  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_storage(monkeypatch):
    """Tests always run on SQLite, even if a local .env sets DATABASE_URL."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(store, "_pg_disabled", False)