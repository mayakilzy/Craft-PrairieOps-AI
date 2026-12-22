"""System endpoints: process health and database/migration readiness.

/health is process-only (no DB). /ready truthfully verifies that the database
is reachable (read-only probe), migrations are current and reports seed
status — a stopped or un-migrated database is never a false green (P00-T02).
"""

import time

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Request
from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError

from ...db import read_only_probe
from ...errors import ApiError
from ...paths import repo_root
from ..demo.seeding import read_seed_marker

router = APIRouter(tags=["system"])

_STARTED_AT = time.monotonic()


def migration_head_revision() -> str:
    cfg = Config(str(repo_root() / "alembic.ini"))
    script = ScriptDirectory.from_config(cfg)
    return script.get_current_head()


def applied_revision(request: Request) -> str | None:
    engine = request.app.state.engine
    with engine.connect() as conn:
        if not inspect(conn).has_table("alembic_version"):
            return None
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


@router.get("/health")
def health(request: Request) -> dict:
    settings = request.app.state.settings
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
        "env": settings.env,
        "demo_mode": settings.demo_mode,
        "uptime_seconds": round(time.monotonic() - _STARTED_AT, 1),
    }


@router.get("/ready")
def ready(request: Request) -> dict:
    settings = request.app.state.settings
    database_url = settings.database_url

    try:
        read_only_probe(database_url)
    except Exception as exc:
        raise ApiError(
            503,
            "not_ready",
            "Database is not reachable.",
            details={"reason": "database_unreachable"},
        ) from exc

    try:
        applied = applied_revision(request)
    except Exception as exc:
        raise ApiError(
            503,
            "not_ready",
            "Database schema is not usable.",
            details={"reason": "database_not_initialized"},
        ) from exc

    head = migration_head_revision()
    if applied != head:
        raise ApiError(
            503,
            "not_ready",
            "Database migrations are not current.",
            details={
                "reason": "migrations_not_current",
                "applied_revision": applied,
                "head_revision": head,
            },
        )

    seed_info: dict = {"seeded": False, "demo": False}
    try:
        with request.app.state.session_factory() as session:
            marker = read_seed_marker(session)
        if marker:
            seed_info = {
                "seeded": True,
                "demo": bool(marker.get("demo")),
                "fixture": marker.get("fixture"),
                "seeded_at": marker.get("seeded_at"),
                "counts": marker.get("counts"),
            }
    except (SQLAlchemyError, ValueError):
        # Ready reflects DB + migrations; seed status is informational.
        seed_info = {"seeded": False, "demo": False, "note": "seed_marker_unreadable"}

    return {
        "status": "ready",
        "version": settings.app_version,
        "env": settings.env,
        "database": {
            "reachable": True,
            "migrations": "current",
            "revision": applied,
        },
        "seed": seed_info,
    }
