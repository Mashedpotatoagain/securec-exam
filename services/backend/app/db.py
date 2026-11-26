"""Database engine and session management."""

from __future__ import annotations

import os
import threading
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


class _TransactionQueue:
    """Lets one SQLite transaction run at a time within this process, in turn.

    SQLite allows a single writer. Left to itself it makes the others retry
    with growing pauses, which is not a queue: under load some requests are
    overtaken again and again until they give up with "database is locked".
    Here they wait in arrival order and the turn is handed directly to the
    next in line. Other processes using the same file still rely on SQLite's
    own retry.
    """

    WAIT_SECONDS = 60.0

    def __init__(self) -> None:
        self._state = threading.Lock()
        self._holder: int | None = None
        self._waiting: deque[tuple[threading.Event, int]] = deque()

    def enter(self, key: int) -> None:
        with self._state:
            if self._holder == key:
                return  # this connection already has the turn
            if self._holder is None and not self._waiting:
                self._holder = key
                return
            ticket = (threading.Event(), key)
            self._waiting.append(ticket)
        if ticket[0].wait(self.WAIT_SECONDS):
            return  # leave() made this connection the holder
        with self._state:
            if ticket in self._waiting:
                self._waiting.remove(ticket)
                raise TimeoutError("the development database stayed busy for too long")
            # The turn was handed over in the instant the wait ran out: it is ours.

    def leave(self, key: int) -> None:
        with self._state:
            if self._holder != key:
                return
            if self._waiting:
                event, self._holder = self._waiting.popleft()
                event.set()
            else:
                self._holder = None

    @property
    def waiting(self) -> int:
        return len(self._waiting)


def _configure_sqlite(engine: Engine) -> None:
    """Make SQLite behave acceptably as a development and test stand-in.

    Every transaction starts with ``BEGIN IMMEDIATE`` so that a read followed by
    a write cannot be interleaved by another writer. This approximates the row
    locks taken with ``SELECT ... FOR UPDATE`` on PostgreSQL (which SQLite
    ignores) by serialising transactions. Production uses PostgreSQL, where
    none of this applies.
    """
    queue = _TransactionQueue()

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection, _record):  # type: ignore[no-untyped-def]
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=20000")
        cursor.close()

    @event.listens_for(engine, "begin")
    def _on_begin(connection):  # type: ignore[no-untyped-def]
        key = id(connection.connection.dbapi_connection)
        queue.enter(key)
        try:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        except BaseException:
            queue.leave(key)
            raise

    # The turn ends when the connection goes back to the pool, which happens
    # after every commit, rollback or close of a session, and when it is discarded.
    @event.listens_for(engine, "checkin")
    def _on_checkin(dbapi_connection, _record):  # type: ignore[no-untyped-def]
        if dbapi_connection is not None:
            queue.leave(id(dbapi_connection))

    @event.listens_for(engine, "invalidate")
    def _on_invalidate(dbapi_connection, _record, _exception):  # type: ignore[no-untyped-def]
        if dbapi_connection is not None:
            queue.leave(id(dbapi_connection))

    @event.listens_for(engine, "close")
    def _on_close(dbapi_connection, _record):  # type: ignore[no-untyped-def]
        if dbapi_connection is not None:
            queue.leave(id(dbapi_connection))


def build_engine(settings: Settings) -> Engine:
    url = settings.database_url
    if url.startswith("sqlite"):
        if ":memory:" not in url:
            path = url.split("///", 1)[-1]
            directory = os.path.dirname(os.path.abspath(path))
            os.makedirs(directory, exist_ok=True)
        options: dict[str, object] = {}
        if ":memory:" not in url:
            # More connections than worker threads, so that a request waits in
            # the transaction queue (in order) and never for a pooled connection.
            options = {"pool_size": 50, "max_overflow": 50, "pool_timeout": 60}
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 20}, **options)
        _configure_sqlite(engine)
        return engine
    return create_engine(
        url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
    )


def get_engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        _engine = build_engine(get_settings())
        _factory = sessionmaker(bind=_engine, expire_on_commit=False, autoflush=False)
    return _engine


def session_factory() -> sessionmaker[Session]:
    get_engine()
    assert _factory is not None
    return _factory


def reset_engine() -> None:
    """Dispose of the engine. Used by tests that switch databases."""
    global _engine, _factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _factory = None


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, rolled back on error."""
    db = session_factory()()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope for background tasks and scripts."""
    db = session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
