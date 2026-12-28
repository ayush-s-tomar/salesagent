import os
import sqlite3
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GROQ_API_KEY", "test-dummy-key")
os.environ.setdefault("TAVILY_API_KEY", "test-dummy-key")

import pytest  # noqa: E402

import memory.store as store  # noqa: E402


class FakeConn:
    def __init__(self, name="c"):
        self.name = name
        self.closed = False
        self.broken = False
        self.executed = []
        self.rollbacks = 0
        self.commits = 0
        self.fail_execute = False
        self.fail_rollback = False

    def execute(self, sql, params=None):
        if self.fail_execute:
            raise RuntimeError("connection lost")
        self.executed.append(sql)

    def commit(self):
        self.commits += 1

    def rollback(self):
        if self.fail_rollback:
            raise RuntimeError("rollback failed")
        self.rollbacks += 1

    def close(self):
        self.closed = True


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def make_pool(max_idle=3):
    made = []

    def connect():
        conn = FakeConn(f"c{len(made)}")
        made.append(conn)
        return conn

    clock = Clock()
    return store._PgPool(connect, max_idle, clock), made, clock


class FakePool:
    def __init__(self):
        self.conn = FakeConn("pooled")
        self.released = []

    def acquire(self):
        return self.conn

    def release(self, conn):
        self.released.append(conn)


@pytest.fixture(autouse=True)
def clean_pool():
    store._reset_pool()
    yield
    store._reset_pool()


# ---------- the pool ----------

def test_a_released_connection_is_reused():
    pool, made, _ = make_pool()
    first = pool.acquire()
    pool.release(first)
    assert pool.acquire() is first
    assert len(made) == 1


def test_a_new_connection_is_opened_when_none_is_idle():
    pool, made, _ = make_pool()
    a, b = pool.acquire(), pool.acquire()
    assert a is not b
    assert len(made) == 2


def test_the_most_recently_used_connection_is_taken_first():
    pool, _, _ = make_pool()
    a, b = pool.acquire(), pool.acquire()
    pool.release(a)
    pool.release(b)
    assert pool.acquire() is b


def test_extra_connections_are_closed_beyond_the_idle_cap():
    pool, _, _ = make_pool(max_idle=2)
    conns = [pool.acquire() for _ in range(4)]
    for conn in conns:
        pool.release(conn)
    assert pool.idle_count() == 2
    assert [c.closed for c in conns].count(True) == 2


def test_a_cap_of_zero_never_keeps_a_connection():
    pool, _, _ = make_pool(max_idle=0)
    conn = pool.acquire()
    pool.release(conn)
    assert conn.closed
    assert pool.idle_count() == 0
    assert pool.acquire() is not conn


def test_release_rolls_back_so_the_next_user_starts_clean():
    pool, _, _ = make_pool()
    conn = pool.acquire()
    pool.release(conn)
    assert conn.rollbacks == 1


def test_a_connection_whose_rollback_fails_is_closed_not_pooled():
    pool, _, _ = make_pool()
    conn = pool.acquire()
    conn.fail_rollback = True
    pool.release(conn)
    assert conn.closed
    assert pool.idle_count() == 0


@pytest.mark.parametrize("attr", ["closed", "broken"])
def test_a_dead_connection_is_not_pooled(attr):
    pool, _, _ = make_pool()
    conn = pool.acquire()
    setattr(conn, attr, True)
    pool.release(conn)
    assert pool.idle_count() == 0


def test_a_connection_that_died_while_idle_is_skipped():
    pool, made, _ = make_pool()
    conn = pool.acquire()
    pool.release(conn)
    conn.broken = True
    fresh = pool.acquire()
    assert fresh is not conn
    assert conn.closed
    assert len(made) == 2


def test_a_recently_used_connection_is_not_tested():
    pool, _, clock = make_pool()
    conn = pool.acquire()
    pool.release(conn)
    clock.now += 10
    assert pool.acquire() is conn
    assert conn.executed == []


def test_a_connection_idle_for_a_while_is_tested_before_reuse():
    pool, _, clock = make_pool()
    conn = pool.acquire()
    pool.release(conn)
    clock.now += 60
    assert pool.acquire() is conn
    assert conn.executed == ["SELECT 1"]


def test_a_connection_that_fails_the_test_is_replaced():
    pool, made, clock = make_pool()
    conn = pool.acquire()
    pool.release(conn)
    conn.fail_execute = True
    clock.now += 60
    fresh = pool.acquire()
    assert fresh is not conn
    assert conn.closed
    assert len(made) == 2


def test_a_connection_idle_for_too_long_is_closed_without_testing():
    pool, _, clock = make_pool()
    conn = pool.acquire()
    pool.release(conn)
    clock.now += 500
    fresh = pool.acquire()
    assert fresh is not conn
    assert conn.closed
    assert conn.executed == []


def test_close_all_closes_every_idle_connection():
    pool, _, _ = make_pool()
    conns = [pool.acquire() for _ in range(3)]
    for conn in conns:
        pool.release(conn)
    pool.close_all()
    assert all(c.closed for c in conns)
    assert pool.idle_count() == 0


def test_many_threads_share_the_pool_safely():
    pool, _, _ = make_pool(max_idle=4)
    errors = []

    def work():
        try:
            for _ in range(50):
                conn = pool.acquire()
                assert not conn.closed  # a connection is never handed out after being closed
                pool.release(conn)
        except Exception as exc:  # pragma: no cover - only on failure
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert pool.idle_count() <= 4


# ---------- settings ----------

@pytest.mark.parametrize("value,expected", [
    (None, 5), ("", 5), ("  ", 5), ("0", 0), ("7", 7), (" 7 ", 7), ("abc", 5), ("-3", 0),
])
def test_pool_size_setting(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("DB_POOL_SIZE", raising=False)
    else:
        monkeypatch.setenv("DB_POOL_SIZE", value)
    assert store._pool_size() == expected


def test_the_shared_pool_is_created_once(monkeypatch):
    monkeypatch.setenv("DB_POOL_SIZE", "2")
    first = store._pg_pool()
    assert store._pg_pool() is first
    store._reset_pool()
    assert store._pg_pool() is not first


# ---------- the connection wrapper ----------

def test_postgres_connections_come_from_the_pool_and_go_back(monkeypatch):
    pool = FakePool()
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@example.invalid/db")
    monkeypatch.setattr(store, "_pg_pool", lambda: pool)
    conn = store._Conn()
    assert conn.pg
    assert conn.raw is pool.conn
    conn.close()
    assert pool.released == [pool.conn]


def test_closing_twice_returns_the_connection_only_once(monkeypatch):
    pool = FakePool()
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@example.invalid/db")
    monkeypatch.setattr(store, "_pg_pool", lambda: pool)
    conn = store._Conn()
    conn.close()
    conn.close()
    assert len(pool.released) == 1


def test_a_session_returns_its_connection_even_when_the_work_fails(monkeypatch):
    pool = FakePool()
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@example.invalid/db")
    monkeypatch.setattr(store, "_pg_pool", lambda: pool)
    with pytest.raises(RuntimeError):
        with store._session():
            raise RuntimeError("boom")
    assert pool.released == [pool.conn]
    assert pool.conn.rollbacks >= 1


def test_a_successful_session_commits_and_returns_the_connection(monkeypatch):
    pool = FakePool()
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@example.invalid/db")
    monkeypatch.setattr(store, "_pg_pool", lambda: pool)
    with store._session():
        pass
    assert pool.conn.commits == 1
    assert pool.released == [pool.conn]


def test_sqlite_connections_are_not_pooled(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "t.db"))
    conn = store._Conn()
    assert not conn.pg
    conn.close()
    with pytest.raises(sqlite3.ProgrammingError):
        conn.raw.execute("SELECT 1")