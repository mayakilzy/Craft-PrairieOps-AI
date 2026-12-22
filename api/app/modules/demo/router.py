"""Demo endpoints: persona list, demo status and the guarded demo reset.

The persona selector is explicitly non-production until P01 (no
authentication here — it only lists SYNTHETIC seeded personas). Reset is
confined to a database that is both running with DEMO_MODE=true and marked
as demo-seeded; it is refused otherwise (P00-T06).
"""

from fastapi import APIRouter, Request
from sqlalchemy import select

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

PERSONA_NOTICE = "Demo persona selector — not production authentication; identity arrives in P01."


@router.get("/personas")
def list_personas(request: Request) -> dict:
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
    return {
        "status": "reset",
        "previous_seed": marker,
        "result": result,
    }
