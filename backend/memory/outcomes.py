"""Outcome tracking: was the email sent, and what happened next.

The user enters outcomes by hand. One row per lead, in a table created on first use so
it works on either storage backend (SQLite or Postgres). The first time a lead is marked
as sent, the stored draft is kept as a snapshot, so the outcome stays tied to the text
that was actually sent even if the email is edited later.
"""
from datetime import datetime, timezone

import memory.store as store

VALID_STATUSES = ("sent", "replied", "meeting", "no_reply")
MAX_NOTE = 500
MAX_DRAFT = 5000
SMALL_SAMPLE = 20

_KEEP = object()  # "leave the existing note alone"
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
                f"CREATE TABLE IF NOT EXISTS lead_outcomes ("
                f"id {pk}, "
                f"lead_id INTEGER UNIQUE REFERENCES leads(id), "
                f"status TEXT NOT NULL, "
                f"note TEXT, "
                f"email_draft TEXT, "
                f"sent_at TEXT, "
                f"updated_at TEXT)"
            )
            conn.commit()
            _ready.add(key)
    except Exception:
        conn.close()
        raise
    return conn


def _clean_note(note):
    return (note or "").strip()[:MAX_NOTE] or None


def save_outcome(lead_id, status, note=_KEEP, email_draft=None):
    """Create or update the outcome for a lead and return it."""
    if status not in VALID_STATUSES:
        raise ValueError("invalid status")
    now = _now()
    conn = _open()
    try:
        existing = conn.execute("SELECT id FROM lead_outcomes WHERE lead_id=?", (lead_id,)).fetchone()
        if existing is not None:
            if note is _KEEP:
                conn.execute(
                    "UPDATE lead_outcomes SET status=?, updated_at=? WHERE lead_id=?",
                    (status, now, lead_id),
                )
            else:
                conn.execute(
                    "UPDATE lead_outcomes SET status=?, note=?, updated_at=? WHERE lead_id=?",
                    (status, _clean_note(note), now, lead_id),
                )
        else:
            draft = (email_draft or "")[:MAX_DRAFT] or None
            conn.execute(
                "INSERT INTO lead_outcomes (lead_id, status, note, email_draft, sent_at, updated_at) "
                "VALUES (?,?,?,?,?,?)",
                (lead_id, status, None if note is _KEEP else _clean_note(note), draft, now, now),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_outcome(lead_id)


def get_outcome(lead_id):
    conn = _open()
    try:
        row = conn.execute(
            "SELECT lead_id, status, note, sent_at, updated_at FROM lead_outcomes WHERE lead_id=?",
            (lead_id,),
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row is not None else None


def delete_outcome(lead_id):
    """Remove an outcome (for a lead marked as sent by mistake). True if one existed."""
    conn = _open()
    try:
        existing = conn.execute("SELECT id FROM lead_outcomes WHERE lead_id=?", (lead_id,)).fetchone()
        if existing is None:
            return False
        conn.execute("DELETE FROM lead_outcomes WHERE lead_id=?", (lead_id,))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_outcomes():
    """Every outcome including the email snapshot, for analysis and export."""
    conn = _open()
    try:
        rows = conn.execute(
            "SELECT lead_id, status, note, email_draft, sent_at, updated_at FROM lead_outcomes ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def outcome_stats():
    rows = list_outcomes()
    total = len(rows)
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in VALID_STATUSES}
    replied_any = counts["replied"] + counts["meeting"]
    return {
        "total_sent": total,
        "awaiting": counts["sent"],
        "replied": counts["replied"],
        "meeting": counts["meeting"],
        "no_reply": counts["no_reply"],
        "reply_rate": round(replied_any / total, 3) if total else None,
        "meeting_rate": round(counts["meeting"] / total, 3) if total else None,
        "sample_is_small": total < SMALL_SAMPLE,
    }