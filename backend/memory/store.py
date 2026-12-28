"""Storage for leads, deals and interactions: Postgres or SQLite, scoped per owner.

If DATABASE_URL is set the app uses Postgres, otherwise a local SQLite file (DB_PATH,
default salesagent.db). Both use the same tables and functions. The SQL is written in
SQLite style and translated for Postgres in _to_pg.

Every lead has an owner (a random id the browser generates; "" is the shared anonymous
space). Reads and writes are filtered by owner, so one visitor never sees another's
leads. Deals and interactions belong to a lead and are reached through it.
"""
import os
import re
import sqlite3
from contextlib import contextmanager
from urllib.parse import urlparse

DB_PATH = os.getenv("DB_PATH", "salesagent.db")

# Set when DATABASE_URL is configured but the database could not be reached or
# initialised at startup. The app then keeps running on SQLite and reports that.
_pg_disabled = False

# Same text format SQLite's CURRENT_TIMESTAMP produces, so both backends return
# identical strings and sort the same way.
_NOW_PG = "to_char(now() at time zone 'utc', 'YYYY-MM-DD HH24:MI:SS')"
_NAMED = re.compile(r"(?<![\w:]):([A-Za-z_]\w*)")


def _use_postgres() -> bool:
    return bool(os.getenv("DATABASE_URL")) and not _pg_disabled


def storage_backend() -> str:
    """Which backend is active right now: "postgres" or "sqlite"."""
    return "postgres" if _use_postgres() else "sqlite"


def _to_pg(sql: str) -> str:
    sql = _NAMED.sub(r"%(\1)s", sql)
    sql = sql.replace("?", "%s")
    return sql.replace("CURRENT_TIMESTAMP", _NOW_PG)


def _plain(value):
    """Turn numpy scalars into plain Python values so every driver accepts them."""
    item = getattr(value, "item", None)
    if callable(item) and not isinstance(value, (str, bytes)):
        try:
            return item()
        except Exception:
            return value
    return value


def _plain_params(params):
    if isinstance(params, dict):
        return {k: _plain(v) for k, v in params.items()}
    return tuple(_plain(v) for v in params)


def _redact(message: str) -> str:
    """Hide the database password if an error message happens to contain it."""
    try:
        password = urlparse(os.getenv("DATABASE_URL", "")).password
    except Exception:
        password = None
    return message.replace(password, "***") if password else message


class _Conn:
    """Small wrapper so the store functions run unchanged on SQLite and Postgres."""

    def __init__(self):
        self.pg = _use_postgres()
        if self.pg:
            import psycopg
            from psycopg.rows import dict_row

            # prepare_threshold=None keeps this working through a pooled connection.
            self.raw = psycopg.connect(
                os.environ["DATABASE_URL"],
                row_factory=dict_row,
                connect_timeout=15,
                prepare_threshold=None,
            )
        else:
            self.raw = sqlite3.connect(DB_PATH)
            self.raw.row_factory = sqlite3.Row
            # WAL lets reads and writes overlap instead of locking the whole file.
            self.raw.execute("PRAGMA journal_mode=WAL;")

    def execute(self, sql, params=()):
        params = _plain_params(params)
        if self.pg:
            return self.raw.execute(_to_pg(sql), params or None)
        return self.raw.execute(sql, params)

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()

    def __getattr__(self, name):
        if name == "raw":
            raise AttributeError(name)
        return getattr(self.raw, name)


def get_conn():
    return _Conn()


@contextmanager
def _session():
    conn = _Conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


_LEADS_COLUMNS = """
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    title TEXT,
    company TEXT,
    location TEXT,
    linkedin_url TEXT,
    email TEXT,
    score REAL DEFAULT 0,
    email_draft TEXT,
    stage TEXT DEFAULT 'Lead',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
"""

_SQLITE_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS leads ({_LEADS_COLUMNS});

CREATE TABLE IF NOT EXISTS deals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER REFERENCES leads(id),
    title TEXT,
    stage TEXT DEFAULT 'Lead',
    score REAL DEFAULT 0,
    value REAL DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    follow_up_date TEXT
);

CREATE TABLE IF NOT EXISTS interactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER REFERENCES leads(id),
    type TEXT,
    content TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

_PG_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS leads (
        id SERIAL PRIMARY KEY,
        owner TEXT NOT NULL DEFAULT '',
        name TEXT NOT NULL,
        title TEXT,
        company TEXT,
        location TEXT,
        linkedin_url TEXT,
        email TEXT,
        score DOUBLE PRECISION DEFAULT 0,
        email_draft TEXT,
        stage TEXT DEFAULT 'Lead',
        created_at TEXT DEFAULT __NOW__,
        updated_at TEXT DEFAULT __NOW__
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS deals (
        id SERIAL PRIMARY KEY,
        lead_id INTEGER REFERENCES leads(id),
        title TEXT,
        stage TEXT DEFAULT 'Lead',
        score DOUBLE PRECISION DEFAULT 0,
        value DOUBLE PRECISION DEFAULT 0,
        created_at TEXT DEFAULT __NOW__,
        updated_at TEXT DEFAULT __NOW__,
        follow_up_date TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS interactions (
        id SERIAL PRIMARY KEY,
        lead_id INTEGER REFERENCES leads(id),
        type TEXT,
        content TEXT,
        created_at TEXT DEFAULT __NOW__
    )
    """,
    # Migrations for tables created by earlier versions.
    "ALTER TABLE leads ADD COLUMN IF NOT EXISTS owner TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE leads DROP CONSTRAINT IF EXISTS leads_linkedin_url_key",
    "ALTER TABLE deals ADD COLUMN IF NOT EXISTS follow_up_date TEXT",
    "CREATE UNIQUE INDEX IF NOT EXISTS leads_owner_url_idx ON leads (owner, linkedin_url)",
]


def _sqlite_migrate_leads(conn):
    """Rebuild an old leads table (UNIQUE(linkedin_url), no owner) into the new shape.

    SQLite cannot drop a unique constraint in place, so the table is copied. Foreign
    keys are not enforced here, which is what the SQLite docs' rebuild recipe assumes.
    """
    columns = [r["name"] for r in conn.execute("PRAGMA table_info(leads)").fetchall()]
    legacy_unique = False
    for idx in conn.execute("PRAGMA index_list(leads)").fetchall():
        if idx["unique"]:
            cols = [r["name"] for r in conn.execute(f"PRAGMA index_info({idx['name']})").fetchall()]
            if cols == ["linkedin_url"]:
                legacy_unique = True
    if "owner" in columns and not legacy_unique:
        return
    keep = [
        c for c in (
            "id", "owner", "name", "title", "company", "location", "linkedin_url",
            "email", "score", "email_draft", "stage", "created_at", "updated_at",
        ) if c in columns
    ]
    col_list = ", ".join(keep)
    conn.raw.executescript(f"""
        BEGIN;
        DROP TABLE IF EXISTS leads_new;
        CREATE TABLE leads_new ({_LEADS_COLUMNS});
        INSERT INTO leads_new ({col_list}) SELECT {col_list} FROM leads;
        DROP TABLE leads;
        ALTER TABLE leads_new RENAME TO leads;
        COMMIT;
    """)


def _init_sqlite():
    conn = _Conn()
    try:
        conn.raw.executescript(_SQLITE_SCHEMA)
        _sqlite_migrate_leads(conn)
        deal_columns = [r["name"] for r in conn.execute("PRAGMA table_info(deals)").fetchall()]
        if "follow_up_date" not in deal_columns:
            conn.execute("ALTER TABLE deals ADD COLUMN follow_up_date TEXT")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS leads_owner_url_idx ON leads (owner, linkedin_url)")
        conn.commit()
    finally:
        conn.close()


def _init_postgres():
    conn = _Conn()
    try:
        for statement in _PG_SCHEMA:
            conn.raw.execute(statement.replace("__NOW__", _NOW_PG))
        conn.commit()
    finally:
        conn.close()


def init_db():
    global _pg_disabled
    if _use_postgres():
        try:
            _init_postgres()
            return
        except Exception as exc:
            _pg_disabled = True
            reason = _redact(str(exc).splitlines()[0][:200]) if str(exc) else ""
            print(
                f"DATABASE_URL is set but Postgres is unavailable ({type(exc).__name__}: {reason}); "
                f"falling back to SQLite at {DB_PATH}. Saved data will not survive a redeploy."
            )
    _init_sqlite()


def _public(row):
    """A row as a dict without the owner id, which is never sent to the browser."""
    if row is None:
        return {}
    data = dict(row)
    data.pop("owner", None)
    return data


_UPSERT_LEAD = """
    INSERT INTO leads (owner, name, title, company, location, linkedin_url, score, email_draft, stage)
    VALUES (:owner, :name, :title, :company, :location, :linkedin_url, :score, :email_draft, :stage)
    ON CONFLICT(owner, linkedin_url) DO UPDATE SET
        name=excluded.name, title=excluded.title, company=excluded.company,
        score=excluded.score, email_draft=excluded.email_draft,
        updated_at=CURRENT_TIMESTAMP
"""


def save_lead(data: dict, owner: str = "") -> int:
    params = dict(data)
    params["owner"] = owner or ""
    for key in ("title", "company", "location", "email_draft", "linkedin_url"):
        params.setdefault(key, None)
    params.setdefault("score", 0)
    params.setdefault("stage", "Lead")
    with _session() as conn:
        if conn.pg:
            return conn.execute(_UPSERT_LEAD + " RETURNING id", params).fetchone()["id"]
        conn.execute(_UPSERT_LEAD, params)
        row = conn.execute(
            "SELECT id FROM leads WHERE owner=? AND linkedin_url IS ?",
            (params["owner"], params["linkedin_url"]),
        ).fetchone()
        return row["id"]


def get_lead(lead_id: int, owner: str = "") -> dict:
    with _session() as conn:
        row = conn.execute("SELECT * FROM leads WHERE id=? AND owner=?", (lead_id, owner or "")).fetchone()
    return _public(row)


def get_all_leads(owner: str = "") -> list:
    with _session() as conn:
        rows = conn.execute(
            "SELECT * FROM leads WHERE owner=? ORDER BY created_at DESC", (owner or "",)
        ).fetchall()
    return [_public(r) for r in rows]


def update_lead(lead_id: int, owner: str = "", **fields) -> dict:
    """Partially update one of the owner's leads. Only non-None fields are applied."""
    allowed = {"name", "title", "company", "location", "email", "stage", "score", "email_draft"}
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not updates:
        return get_lead(lead_id, owner)

    set_clause = ", ".join(f"{k}=:{k}" for k in updates)
    updates["lead_id_key"] = lead_id
    updates["owner_key"] = owner or ""

    with _session() as conn:
        conn.execute(
            f"UPDATE leads SET {set_clause}, updated_at=CURRENT_TIMESTAMP "
            f"WHERE id=:lead_id_key AND owner=:owner_key",
            updates,
        )
    return get_lead(lead_id, owner)


def save_deal(data: dict) -> int:
    """Create a deal for a lead, or refresh the existing one.

    One deal per lead: re-running the agent on the same profile updates the title,
    score and follow-up date but keeps the stage, so a deal that was moved down the
    pipeline is not reset to 'Lead'. The caller has already checked that the lead is
    the visitor's own.
    """
    with _session() as conn:
        existing = conn.execute(
            "SELECT id FROM deals WHERE lead_id=? ORDER BY id LIMIT 1",
            (data.get("lead_id"),),
        ).fetchone()
        if existing:
            deal_id = existing["id"]
            conn.execute(
                "UPDATE deals SET title=?, score=?, follow_up_date=COALESCE(?, follow_up_date), "
                "updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (data.get("title"), data.get("score", 0), data.get("follow_up_date"), deal_id),
            )
            return deal_id

        params = dict(data)
        params.setdefault("follow_up_date", None)
        insert = (
            "INSERT INTO deals (lead_id, title, stage, score, follow_up_date) "
            "VALUES (:lead_id, :title, :stage, :score, :follow_up_date)"
        )
        if conn.pg:
            return conn.execute(insert + " RETURNING id", params).fetchone()["id"]
        return conn.execute(insert, params).lastrowid


def get_all_deals(owner: str = "") -> list:
    with _session() as conn:
        rows = conn.execute(
            """
            SELECT d.*, l.name as lead_name, l.company, l.email
            FROM deals d JOIN leads l ON d.lead_id = l.id
            WHERE l.owner = ?
            ORDER BY d.created_at DESC
            """,
            (owner or "",),
        ).fetchall()
    return [dict(r) for r in rows]


def update_deal_stage(deal_id: int, stage: str, owner: str = "") -> bool:
    """Move one of the owner's deals. Returns False if there is no such deal for them."""
    owner = owner or ""
    with _session() as conn:
        cur = conn.execute(
            "UPDATE deals SET stage=?, updated_at=CURRENT_TIMESTAMP "
            "WHERE id=? AND lead_id IN (SELECT id FROM leads WHERE owner=?)",
            (stage, deal_id, owner),
        )
        if cur.rowcount < 1:
            return False
        # Keep the owning lead's stage in sync so the Leads and Pipeline pages agree.
        conn.execute(
            "UPDATE leads SET stage=?, updated_at=CURRENT_TIMESTAMP "
            "WHERE id=(SELECT lead_id FROM deals WHERE id=?) AND owner=?",
            (stage, deal_id, owner),
        )
        return True


def log_interaction(lead_id: int, type_: str, content: str):
    with _session() as conn:
        conn.execute(
            "INSERT INTO interactions (lead_id, type, content) VALUES (?,?,?)",
            (lead_id, type_, content),
        )


def get_interactions(lead_id: int, owner: str = "") -> list:
    with _session() as conn:
        rows = conn.execute(
            "SELECT i.* FROM interactions i JOIN leads l ON i.lead_id = l.id "
            "WHERE i.lead_id=? AND l.owner=? ORDER BY i.created_at DESC",
            (lead_id, owner or ""),
        ).fetchall()
    return [dict(r) for r in rows]