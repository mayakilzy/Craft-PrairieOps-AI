"""Demo endpoints: personas for the demo login helper, status, clock, reset.

P01: the persona listing feeds the demo sign-in helper only and is disabled
outside demo mode (P01-T06). The demo clock makes consent expiry testable
end-to-end (P01-T04). Reset stays confined to a demo-seeded database and
additionally clears sessions, consents, audit events, data requests and
the clock override.
"""

from datetime import datetime as dt_datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from ... import clock
from ...errors import ApiError
from ...paths import repo_root
from ...provenance import DEMO_SEED_ORIGIN, DEMO_SEED_SOURCE
from ..governance.models import AppUser, Membership, Organization
from .seeding import (
    ResetRefused,
    ensure_reset_allowed,
    read_seed_marker,
    reset_demo_database,
)

router = APIRouter(prefix="/demo", tags=["demo"])

PERSONA_NOTICE = (
    "Demo login helper — lists synthetic personas and their demo password "
    "pattern. Disabled outside demo mode; real identity provider integration "
    "is out of demo scope."
)


def _require_demo_mode(request: Request) -> None:
    if not request.app.state.settings.demo_mode:
        raise ApiError(403, "demo_disabled", "Demo access is disabled outside demo mode.")


@router.get("/personas")
def list_personas(request: Request) -> dict:
    _require_demo_mode(request)
    factory = request.app.state.session_factory
    with factory() as session:
        rows = session.execute(
            select(AppUser, Membership, Organization)
            .join(Membership, Membership.user_id == AppUser.id)
            .join(Organization, Organization.id == Membership.org_id)
            .order_by(Organization.ref, Membership.role)
        ).all()
        personas: dict[str, dict] = {}
        for user, membership, org in rows:
            entry = personas.setdefault(
                user.ref,
                {
                    "id": user.id,
                    "ref": user.ref,
                    "display_name": user.display_name,
                    "demo_password_hint": f"demo-{user.ref}",
                    "memberships": [],
                },
            )
            entry["memberships"].append(
                {
                    "org_id": org.id,
                    "org_ref": org.ref,
                    "org_name": org.display_name,
                    "org_type": org.org_type,
                    "role": membership.role,
                }
            )
    return {
        "items": list(personas.values()),
        "meta": {
            "origin": DEMO_SEED_ORIGIN.value,
            "source": DEMO_SEED_SOURCE,
            "demo": True,
            "notice": PERSONA_NOTICE,
        },
    }


@router.get("/status")
def demo_status(request: Request) -> dict:
    settings = request.app.state.settings
    factory = request.app.state.session_factory
    with factory() as session:
        marker = read_seed_marker(session)
    database_engine = request.app.state.engine.url.get_backend_name()
    return {
        "demo_mode": settings.demo_mode,
        "demo_environment": settings.env == "dev" and settings.demo_mode,
        "seed": marker or {"seeded": False},
        "database_engine": database_engine,
    }


class ClockBody(BaseModel):
    now: str


@router.post("/clock")
def set_demo_clock(request: Request, body: ClockBody) -> dict:
    """Advance the demo clock (demo mode only) for expiry testing (P01-T04)."""
    _require_demo_mode(request)
    try:
        value = dt_datetime.fromisoformat(body.now.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ApiError(422, "validation", "now must be an ISO-8601 datetime.") from exc
    if value.tzinfo is None:
        raise ApiError(422, "validation", "now must include a timezone (UTC).")
    clock.set_now(value)
    return {"clock_now": clock.utcnow().isoformat(), "injected": True}


@router.get("/clock")
def get_demo_clock(request: Request) -> dict:
    _require_demo_mode(request)
    return {"clock_now": clock.utcnow().isoformat(), "injected": clock.is_injected()}


@router.delete("/clock")
def clear_demo_clock(request: Request) -> dict:
    _require_demo_mode(request)
    clock.clear()
    return {"clock_now": clock.utcnow().isoformat(), "injected": False}


@router.post("/reset")
def reset(request: Request) -> dict:
    factory = request.app.state.session_factory
    try:
        with factory() as session:
            marker = ensure_reset_allowed(request.app.state.settings, session)
            result = reset_demo_database(session, repo_root())
            session.commit()
    except ResetRefused as exc:
        raise ApiError(403, exc.code, exc.message) from exc
    clock.clear()
    return {
        "status": "reset",
        "previous_seed": marker,
        "result": result,
    }
