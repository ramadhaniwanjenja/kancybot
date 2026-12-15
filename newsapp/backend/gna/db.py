"""Engine and session factory."""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from gna.config import get_settings

_engine = None
_factory: sessionmaker | None = None


def engine():
    global _engine, _factory
    if _engine is None:
        url = get_settings().database_url
        kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
        _engine = create_engine(url, **kw)
        if url.startswith("sqlite"):
            @event.listens_for(_engine, "connect")
            def _fk(conn, _):  # enforce foreign keys like Postgres does
                conn.execute("PRAGMA foreign_keys=ON")
        _factory = sessionmaker(_engine, expire_on_commit=False)
    return _engine


def SessionLocal() -> Session:
    engine()
    return _factory()


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def reset_for_tests(url: str) -> None:
    global _engine, _factory
    _engine = None
    _factory = None
    get_settings().database_url = url
