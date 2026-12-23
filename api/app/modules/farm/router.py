"""Farm endpoints — server-side org scoping (P01-T02).

Every handler requires a session, an allowed role and a FARM-type active
organization. Queries are filtered by the session's active org; direct
access to another tenant's field returns a generic 404 (no existence or ID
leak), and non-farm identities (providers, regional, platform admin) get
403 with no records — there is no implicit universal read.
"""

import csv
import io
import json

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select

from ...auth_deps import AuthContext, check_permission, get_auth_context
from ...errors import ApiError
from ...provenance import DEMO_SEED_ORIGIN, DEMO_SEED_SOURCE
from ..farm.models import Field, Season
from ..governance.audit import record_event
from ..governance.models import Organization

router = APIRouter(prefix="/farm", tags=["farm"])


def _require_farm_org(ctx: AuthContext) -> None:
    if ctx.org.org_type != "FARM":
        raise ApiError(
            403,
            "farm_org_required",
            "Farm data requires an active farm organization membership.",
        )


def _field_item(field: Field, org: Organization, season: Season) -> dict:
    return {
        "id": field.id,
        "ref": field.ref,
        "name": field.name,
        "crop": field.crop_code,
        "declared_area_ac": float(field.declared_area_ac),
        "area_source": field.area_source,
        "owner_org": {"ref": org.ref, "name": org.display_name, "type": org.org_type},
        "season": {"ref": season.ref, "year": season.year},
        "geometry": json.loads(field.geometry_json),
        "provenance": {
            "origin": field.origin,
            "source": field.source_ref,
            "ingested_at": field.created_at.isoformat(),
            "demo": True,
        },
    }


def _scoped_fields(session, org_id: str) -> list[tuple[Field, Organization, Season]]:
    """Only the active org's rows are ever selected (no post-filter)."""
    return list(
        session.execute(
            select(Field, Organization, Season)
            .join(Organization, Organization.id == Field.owner_org_id)
            .join(Season, Season.id == Field.season_id)
            .where(Field.owner_org_id == org_id)
            .order_by(Field.ref)
        ).all()
    )


@router.get("/fields")
def list_fields(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    owner: str | None = None,
) -> dict:
    # Org type first, then role: a provider/regional/system identity learns
    # that farm data needs a farm org before any role detail is involved.
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    if owner and owner != ctx.org.ref:
        # Asking for another organization's data is denied with no records
        # and no information about that organization (P01-T02).
        raise ApiError(403, "forbidden", "You may only access your own organization's fields.")
    factory = request.app.state.session_factory
    with factory() as session:
        rows = _scoped_fields(session, ctx.org.id)
        items = [_field_item(field, org, season) for field, org, season in rows]
    return {
        "items": items,
        "meta": {
            "count": len(items),
            "org_ref": ctx.org.ref,
            "origin": DEMO_SEED_ORIGIN.value,
            "source": DEMO_SEED_SOURCE,
            "notice": "Synthetic demo records, scoped to your organization.",
        },
    }


@router.get("/fields/{field_id}")
def get_field(
    field_id: str,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    factory = request.app.state.session_factory
    with factory() as session:
        # Ownership constraint in the query itself: another tenant's id
        # matches no row at all, so the generic 404 discloses nothing
        # (review-01 Task 6).
        row = session.execute(
            select(Field, Organization, Season)
            .join(Organization, Organization.id == Field.owner_org_id)
            .join(Season, Season.id == Field.season_id)
            .where(
                (Field.id == field_id) | (Field.ref == field_id),
                Field.owner_org_id == ctx.org.id,
            )
        ).first()
        if row is None:
            raise ApiError(404, "not_found", "Field not found.")
        item = _field_item(row[0], row[1], row[2])
    return item


@router.get("/export.csv")
def export_fields(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
):
    """CSV export of the active org's fields only (audited)."""
    _require_farm_org(ctx)
    check_permission(ctx, "farm.export")
    factory = request.app.state.session_factory
    with factory() as session:
        rows = _scoped_fields(session, ctx.org.id)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["ref", "name", "crop", "declared_area_ac", "season_ref"])
        for field, _org, season in rows:
            writer.writerow(
                [field.ref, field.name, field.crop_code, float(field.declared_area_ac), season.ref]
            )
        record_event(
            session,
            action="farm.exported",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="farm_export",
            target_ref=ctx.org.ref,
            details={"row_count": len(rows)},
        )
        session.commit()
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="fields_{ctx.org.ref}.csv"'},
    )
