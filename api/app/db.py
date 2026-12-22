"""Database engine/session plumbing.

All persistence goes through SQLAlchemy models and Alembic migrations so the
demo (SQLite) and deployment (PostgreSQL/PostGIS) environments share one code
path. See docs/decisions/2026-12-22_sqlite-dev-datastore.md.
"""

import datetime as dt
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    sessionmaker,
)
from sqlalchemy.types import DateTime


class Base(DeclarativeBase):
    """Declarative base for all domain models."""


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class TimestampMixin:
    """UTC created/updated timestamps shared by domain rows (CONTRACTS §1)."""

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


def create_engine_for(database_url: str) -> Engine:
    url = make_url(database_url)
    connect_args: dict = {}
    if url.get_backend_name() == "sqlite":
        connect_args["check_same_thread"] = False
        db_path = url.database
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(database_url, connect_args=connect_args, future=True)


def create_session_factory(
    database_url: str | None = None, engine: Engine | None = None
) -> sessionmaker[Session]:
    """Session factory bound to an existing engine (preferred) or a new one."""
    engine = engine or create_engine_for(database_url or "")
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def read_only_probe(database_url: str) -> None:
    """Probe the database without creating or modifying it.

    SQLite creates missing files on connect, which would turn a stopped
    database into a false green. Opening read-only makes a missing or
    unreadable database fail loudly (P00-T02).
    """
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database not in (None, ":memory:"):
        probe_url = database_url.replace("sqlite:///", "sqlite:///file:", 1)
        sep = "&" if "?" in probe_url else "?"
        engine = create_engine(
            f"{probe_url}{sep}mode=ro&uri=true",
            connect_args={"check_same_thread": False},
        )
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
        finally:
            engine.dispose()
    else:
        engine = create_engine(database_url)
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
        finally:
            engine.dispose()


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Transaction-per-call scope used by scripts (commit or rollback)."""
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
