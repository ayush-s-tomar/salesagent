"""Email feedback: one thumbs up or down per lead, with an optional reason.

The table is created on first use, so this works on whichever storage backend
memory.store is using (SQLite or Postgres) without touching init_db. A rating keeps
a snapshot of the email text it was given for, so the label stays attached to the
right draft even if the email is edited later.
"""
from datetime import datetime, timezone

import memory.store as store

VALID_RATINGS = ("up", "down")
MAX_REASON = 500
MAX_DRAFT = 5000

# One entry per (backend, database file), so CREATE TABLE runs once and not per call.
_ready = set()


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _open():
    conn = store.get_conn()
    try:
        pg = bool(getattr(conn, "pg", False))
        key = (pg, store.DB_PATH)
        if key not in _ready:
            pk = "SERIAL PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS email_feedback ("
                f"id {pk}, "
                f"lead_id INTEGER UNIQUE REFERENCES leads(id), "
                f"rating TEXT NOT NULL, "
                f"reason TEXT, "
                f"email_draft TEXT, "
                f"created_at TEXT, "
                f"updated_at TEXT)"
            )
            conn.commit()
            _ready.add(key)
    except Exception:
        conn.close()
        raise
    return conn


def save_feedback(lead_id, rating, reason=None, email_draft=None):
    """Create or replace the rating for a lead and return it."""
    if rating not in VALID_RATINGS:
        raise ValueError("rating must be 'up' or 'down'")
    reason = (reason or "").strip()[:MAX_REASON] or None
    draft = (email_draft or "")[:MAX_DRAFT] or None
    now = _now()
    conn = _open()
    try:
        existing = conn.execute("SELECT id FROM email_feedback WHERE lead_id=?", (lead_id,)).fetchone()
        if existing is not None:
            conn.execute(
                "UPDATE email_feedback SET rating=?, reason=?, email_draft=?, updated_at=? WHERE lead_id=?",
                (rating, reason, draft, now, lead_id),
            )
        else:
            conn.execute(
                "INSERT INTO email_feedback (lead_id, rating, reason, email_draft, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?)",
                (lead_id, rating, reason, draft, now, now),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_feedback(lead_id)


def get_feedback(lead_id):
    """The current rating for a lead, or None."""
    conn = _open()
    try:
        row = conn.execute(
            "SELECT lead_id, rating, reason, created_at, updated_at FROM email_feedback WHERE lead_id=?",
            (lead_id,),
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row is not None else None


def list_feedback():
    """Every rating, including the email snapshot, for analysis and export."""
    conn = _open()
    try:
        rows = conn.execute(
            "SELECT lead_id, rating, reason, email_draft, created_at, updated_at FROM email_feedback ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def feedback_stats():
    rows = list_feedback()
    return {
        "total": len(rows),
        "up": sum(1 for r in rows if r["rating"] == "up"),
        "down": sum(1 for r in rows if r["rating"] == "down"),
        "with_reason": sum(1 for r in rows if r.get("reason")),
    }