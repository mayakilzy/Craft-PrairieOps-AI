"""Demo endpoints: personas for the demo login helper, status, clock, reset.

Security posture after review-01 Task 2/6:
- persona listing stays available to the demo sign-in helper (demo mode
  only) but lists SYNTHETIC users only — never any other record type;
- the demo clock and the demo reset are environment operations: they
  require an authenticated session whose role carries `demo.manage`
  (platform admin), plus the CSRF token for state-changing calls, and are
  additionally confined to demo mode;
- demo sessions (synthetic users) are rejected entirely when demo mode is
  off (auth_deps), so no demo operation survives that switch;
- the reset deletes only SYNTHETIC demo rows — non-synthetic records in
  an accidentally mixed database are left untouched.
"""

from datetime import datetime as dt_datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from ... import clock
from ...auth_deps import AuthContext, _load_context, verify_csrf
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


def _require_demo_operator(request: Request, *, csrf: bool) -> AuthContext:
    """Demo environment operations need a signed-in demo operator.

    Simplest reliable policy compatible with the current architecture: the
    platform admin (SYSTEM org, `demo.manage` permission) operates the
    demo environment. Checks run in a stable order — demo-mode availability,
    authentication, permission, then CSRF — so each caller gets the most
    meaningful code (review-01 Task 2).
    """
    _require_demo_mode(request)
    ctx = _load_context(request)
    if ctx is None:
        raise ApiError(401, "session_invalid", "Sign-in required.")
    if "demo.manage" not in ctx.permissions:
        raise ApiError(403, "forbidden", "Your role does not permit this action.")
    if csrf:
        verify_csrf(request)
    return ctx


@router.get("/personas")
def list_personas(request: Request) -> dict:
    _require_demo_mode(request)
    factory = request.app.state.session_factory
    with factory() as session:
        rows = session.execute(
            select(AppUser, Membership, Organization)
            .join(Membership, Membership.user_id == AppUser.id)
            .join(Organization, Organization.id == Membership.org_id)
            # Only intended synthetic demo records are ever exposed — and
            # memberships in non-synthetic organizations never appear either
            # (review-02 Task 1). The membership row itself must be
            # synthetic too (owner maintenance item): a non-synthetic
            # membership between two synthetic records stays hidden.
            .where(
                AppUser.origin == DEMO_SEED_ORIGIN.value,
                Membership.origin == DEMO_SEED_ORIGIN.value,
                Organization.origin == DEMO_SEED_ORIGIN.value,
            )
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
def set_demo_clock(
    request: Request,
    body: ClockBody,
) -> dict:
    """Advance the demo clock (demo operator only) for expiry testing (P01-T04)."""
    _require_demo_operator(request, csrf=True)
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
    _require_demo_operator(request, csrf=False)
    return {"clock_now": clock.utcnow().isoformat(), "injected": clock.is_injected()}


@router.delete("/clock")
def clear_demo_clock(request: Request) -> dict:
    _require_demo_operator(request, csrf=True)
    clock.clear()
    return {"clock_now": clock.utcnow().isoformat(), "injected": False}


@router.post("/reset")
def reset(request: Request) -> dict:
    _require_demo_operator(request, csrf=True)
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
