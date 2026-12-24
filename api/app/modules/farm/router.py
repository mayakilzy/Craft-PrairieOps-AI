"""Farm endpoints — seasons, fields, readiness and twin summary (P02).

Server-side org scoping as in P01: every handler requires a session, an
allowed role and a FARM-type active organization; queries filter by the
session's active org, and another tenant's ids match no row at all (generic
404, no existence leak). Write handlers additionally require the
`farm.manage` permission and CSRF.

Geometry is validated by the pure-Python geo engine (ENGINES §1): declared
and computed acreage are stored separately, discrepancies beyond the 5%
demo tolerance are flagged REVIEW_REQUIRED, and same-season active
overlaps are surfaced as explicit review gates (intentional overlap only
after acknowledgement), never silently accepted.
"""

import json
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from pydantic import Field as PydField
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...auth_deps import AuthContext, check_permission, get_auth_context, verify_csrf
from ...clock import as_utc, utcnow
from ...errors import ApiError
from ...provenance import DEMO_SEED_ORIGIN, DEMO_SEED_SOURCE
from ..governance.models import Organization
from . import geo
from .events import emit_domain_event
from .models import CropReadiness, Field, Season, WorkTask

router = APIRouter(prefix="/farm", tags=["farm"])

READINESS_STATUSES = {"READY", "NOT_READY", "UNKNOWN"}
FIELD_STATES = {"ACTIVE", "ARCHIVED"}


def _require_farm_org(ctx: AuthContext) -> None:
    if ctx.org.org_type != "FARM":
        raise ApiError(
            403,
            "farm_org_required",
            "Farm data requires an active farm organization membership.",
        )


def _is_demo(request: Request) -> bool:
    """Rows created while the app runs in demo mode are flagged so the
    reset guard can tell disposable demo data from genuine records."""
    return bool(getattr(request.app.state.settings, "demo_mode", False))


def _duplicate_ref(kind: str, ref: str) -> ApiError:
    return ApiError(
        409,
        "duplicate_ref",
        f"A {kind} with reference '{ref}' already exists in your organization.",
        details={"ref": ref},
    )


def _field_geometry(field: Field) -> dict | None:
    """The stored geometry, or None for geometry-free (CSV) fields —
    never an empty dict that would masquerade as a real boundary."""
    if not field.geometry_json:
        return None
    try:
        geometry = json.loads(field.geometry_json)
    except (ValueError, TypeError):
        return None
    if (
        isinstance(geometry, dict)
        and geometry.get("type") in ("Polygon", "MultiPolygon")
        and geometry.get("coordinates")
    ):
        return geometry
    return None


def _readiness_item(rec: CropReadiness) -> dict:
    return {
        "status": rec.status,
        "observed_at": as_utc(rec.observed_at).isoformat(),
        "moisture_pct": float(rec.moisture_pct) if rec.moisture_pct is not None else None,
        "notes": rec.notes,
        "source": rec.source,
        "confirmed_by": "user",
        "recorded_at": as_utc(rec.created_at).isoformat(),
    }


def _area_detail(field: Field) -> dict | None:
    if field.computed_area_ac is None:
        return None
    comparison = geo.compare_area(float(field.declared_area_ac), float(field.computed_area_ac))
    return {
        "declared_area_ac": float(field.declared_area_ac),
        "computed_area_ac": float(field.computed_area_ac),
        "difference_ac": comparison["difference_ac"],
        "difference_pct": comparison["difference_pct"],
        "tolerance_pct": comparison["tolerance_pct"],
        "status": field.area_comparison,
    }


def _latest_readiness(session, field_id: str) -> dict | None:
    rec = session.scalar(
        select(CropReadiness)
        .where(CropReadiness.field_id == field_id)
        .order_by(CropReadiness.observed_at.desc(), CropReadiness.created_at.desc())
        .limit(1)
    )
    return _readiness_item(rec) if rec is not None else None


def _field_item(
    field: Field,
    org: Organization,
    season: Season,
    *,
    readiness: dict | None = None,
    overlap_with: list[str] | None = None,
) -> dict:
    return {
        "id": field.id,
        "ref": field.ref,
        "name": field.name,
        "crop": field.crop_code,
        "declared_area_ac": float(field.declared_area_ac),
        "area_source": field.area_source,
        "area_detail": _area_detail(field),
        "state": field.state,
        "state_version": field.state_version,
        "readiness": readiness,
        "overlap_with": overlap_with or [],
        "owner_org": {"ref": org.ref, "name": org.display_name, "type": org.org_type},
        "season": {"ref": season.ref, "year": season.year},
        # None for geometry-free fields — an honest "no boundary", never an
        # empty object pretending to be one.
        "geometry": _field_geometry(field),
        "has_geometry": _field_geometry(field) is not None,
        "provenance": {
            "origin": field.origin,
            "source": field.source_ref,
            "ingested_at": as_utc(field.created_at).isoformat(),
            "demo": field.demo,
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


def _field_row(session, ctx: AuthContext, field_ref: str):
    """One owned field row (by id or ref) or None — cross-tenant ids match
    no row, so the generic 404 discloses nothing."""
    return session.execute(
        select(Field, Organization, Season)
        .join(Organization, Organization.id == Field.owner_org_id)
        .join(Season, Season.id == Field.season_id)
        .where(
            (Field.id == field_ref) | (Field.ref == field_ref),
            Field.owner_org_id == ctx.org.id,
        )
    ).first()


def _season_row(session, ctx: AuthContext, season_ref: str) -> Season | None:
    """A season is visible when it is the org's own or the shared demo seed."""
    return session.scalar(
        select(Season).where(
            Season.ref == season_ref,
            (Season.org_id == ctx.org.id) | (Season.org_id.is_(None)),
        )
    )


def _overlap_map(session, org_id: str) -> dict[str, list[str]]:
    """Active same-season overlaps between this org's fields (ENGINES §1).
    Geometry-free fields (CSV tabular rows) take no part — they have no
    boundary to overlap."""
    fields = list(
        session.scalars(select(Field).where(Field.owner_org_id == org_id, Field.state == "ACTIVE"))
    )
    by_ref: dict[str, dict] = {}
    season_by_ref: dict[str, str] = {}
    for f in fields:
        geometry = _field_geometry(f)
        if geometry is None:
            continue
        by_ref[f.ref] = geometry
        season_by_ref[f.ref] = f.season_id
    overlaps: dict[str, list[str]] = {f.ref: [] for f in fields}
    refs = sorted(by_ref)
    for i, a in enumerate(refs):
        for b in refs[i + 1 :]:
            if season_by_ref[a] != season_by_ref[b]:
                continue
            if geo.geometries_overlap(by_ref[a], by_ref[b]):
                overlaps[a].append(b)
                overlaps[b].append(a)
    return overlaps


def _validate_and_prepare_geometry(
    body_geometry: dict, crs: str | None
) -> tuple[dict, geo.GeometryResult]:
    result = geo.validate_geometry(body_geometry, crs=crs)
    if not result.valid:
        raise ApiError(
            422,
            "invalid_geometry",
            "Field geometry is invalid.",
            details={"geometry": [e.message for e in result.errors]},
        )
    return result.geometry, result


class FieldBody(BaseModel):
    ref: str = PydField(min_length=1, max_length=64)
    name: str = PydField(min_length=1, max_length=200)
    crop_code: str = PydField(min_length=1, max_length=64)
    season_ref: str = PydField(min_length=1, max_length=64)
    declared_area_ac: float = PydField(  # persistence minimum (0.01 ac)
        ge=geo.MIN_DECLARED_AREA_AC, allow_inf_nan=False
    )
    geometry: dict
    crs: str | None = None
    accept_overlap: bool = False


class FieldPatchBody(BaseModel):
    name: str | None = PydField(default=None, min_length=1, max_length=200)
    crop_code: str | None = PydField(default=None, min_length=1, max_length=64)
    declared_area_ac: float | None = PydField(  # persistence minimum (0.01 ac)
        default=None, ge=geo.MIN_DECLARED_AREA_AC, allow_inf_nan=False
    )
    geometry: dict | None = None
    crs: str | None = None
    state: str | None = None
    accept_overlap: bool = False
    expected_version: int


class SeasonBody(BaseModel):
    ref: str = PydField(min_length=1, max_length=64)
    year: int = PydField(ge=2000, le=2100)
    start_at: str | None = None
    end_at: str | None = None


class ReadinessBody(BaseModel):
    status: str
    moisture_pct: float | None = PydField(default=None, ge=0, le=100)
    notes: str | None = PydField(default=None, max_length=2000)
    observed_at: str | None = None


def _parse_utc(value: str, field_name: str):
    """Parse an ISO-8601 datetime string; normalize to UTC (review-02 rule)."""
    try:
        import datetime as dt

        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ApiError(
                422,
                "validation",
                f"{field_name} must include a timezone (UTC).",
                details={field_name: value},
            )
        return as_utc(parsed)
    except ApiError:
        raise
    except (ValueError, TypeError):
        raise ApiError(
            422, "validation", f"{field_name} must be an ISO-8601 datetime string."
        ) from None


# ---------------------------------------------------------------------------
# Seasons
# ---------------------------------------------------------------------------


@router.get("/seasons")
def list_seasons(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    factory = request.app.state.session_factory
    with factory() as session:
        seasons = list(
            session.scalars(
                select(Season)
                .where((Season.org_id == ctx.org.id) | (Season.org_id.is_(None)))
                .order_by(Season.year.desc(), Season.ref)
            )
        )
        items = []
        for season in seasons:
            field_count = len(
                list(
                    session.scalars(
                        select(Field.id).where(
                            Field.owner_org_id == ctx.org.id, Field.season_id == season.id
                        )
                    )
                )
            )
            items.append(
                {
                    "ref": season.ref,
                    "year": season.year,
                    "scope": "OWN" if season.org_id == ctx.org.id else "SHARED_DEMO",
                    "start_at": as_utc(season.start_at).isoformat() if season.start_at else None,
                    "end_at": as_utc(season.end_at).isoformat() if season.end_at else None,
                    "field_count": field_count,
                }
            )
    return {"items": items, "meta": {"org_ref": ctx.org.ref, "count": len(items)}}


@router.post("/seasons")
def create_season(
    body: SeasonBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    factory = request.app.state.session_factory
    with factory() as session:
        # Refs are organization-scoped; the shared synthetic seasons are the
        # one explicit exception — creating a ref that collides with one is
        # refused with a clear message (review-01 Task 4).
        own = session.scalar(
            select(Season).where(Season.ref == body.ref, Season.org_id == ctx.org.id)
        )
        shared = session.scalar(
            select(Season).where(Season.ref == body.ref, Season.org_id.is_(None))
        )
        if own is not None:
            raise _duplicate_ref("season", body.ref)
        if shared is not None:
            raise ApiError(
                409,
                "duplicate_ref",
                f"Reference '{body.ref}' belongs to the shared synthetic season "
                "(visible to every farm demo organization); choose your own reference.",
                details={"ref": body.ref, "scope": "SHARED_DEMO"},
            )
        start = _parse_utc(body.start_at, "start_at") if body.start_at else None
        end = _parse_utc(body.end_at, "end_at") if body.end_at else None
        if start and end and end <= start:
            raise ApiError(
                422,
                "validation",
                "Season end must be after start.",
                details={"end_at": "end_before_start"},
            )
        season = Season(
            id=str(uuid.uuid4()),
            ref=body.ref,
            year=body.year,
            org_id=ctx.org.id,
            region_id=ctx.org.region_id if hasattr(ctx.org, "region_id") else None,
            start_at=start,
            end_at=end,
            origin="DERIVED",
            demo=_is_demo(request),
        )
        session.add(season)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.season.created",
            resource_type="season",
            resource_ref=body.ref,
        )
        try:
            session.commit()
        except IntegrityError:
            # A concurrent create with the same (org, ref) hit the composite
            # unique index first — the database boundary decides the race.
            session.rollback()
            raise _duplicate_ref("season", body.ref) from None
        item = {
            "ref": season.ref,
            "year": season.year,
            "scope": "OWN",
            "start_at": as_utc(season.start_at).isoformat() if season.start_at else None,
            "end_at": as_utc(season.end_at).isoformat() if season.end_at else None,
            "field_count": 0,
        }
    return item


# ---------------------------------------------------------------------------
# Fields
# ---------------------------------------------------------------------------


@router.get("/fields")
def list_fields(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    owner: str | None = None,
    state: str | None = None,
) -> dict:
    # Org type first, then role: a provider/regional/system identity learns
    # that farm data needs a farm org before any role detail is involved.
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    if owner and owner != ctx.org.ref:
        # Asking for another organization's data is denied with no records
        # and no information about that organization (P01-T02).
        raise ApiError(403, "forbidden", "You may only access your own organization's fields.")
    if state is not None and state not in FIELD_STATES:
        raise ApiError(422, "validation", f"state must be one of {sorted(FIELD_STATES)}.")
    factory = request.app.state.session_factory
    with factory() as session:
        rows = _scoped_fields(session, ctx.org.id)
        overlaps = _overlap_map(session, ctx.org.id)
        items = []
        for field, org, season in rows:
            if state is not None and field.state != state:
                continue
            items.append(
                _field_item(
                    field,
                    org,
                    season,
                    readiness=_latest_readiness(session, field.id),
                    overlap_with=overlaps.get(field.ref),
                )
            )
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
        # matches no row at all, so the generic 404 discloses nothing.
        row = _field_row(session, ctx, field_id)
        if row is None:
            raise ApiError(404, "not_found", "Field not found.")
        field, org, season = row
        overlaps = _overlap_map(session, ctx.org.id)
        item = _field_item(
            field,
            org,
            season,
            readiness=_latest_readiness(session, field.id),
            overlap_with=overlaps.get(field.ref),
        )
    return item


@router.post("/fields")
def create_field(
    body: FieldBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Create a field with validated geometry (P02-T01/T03/T04/T05)."""
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    factory = request.app.state.session_factory
    normalized, geo_result = _validate_and_prepare_geometry(body.geometry, body.crs)
    with factory() as session:
        # Refs are scoped to the owning organization (review-01 Task 4):
        # another farm's field with the same ref is invisible here and has
        # no effect on this check; the composite unique index decides races.
        if (
            session.scalar(
                select(Field).where(Field.ref == body.ref, Field.owner_org_id == ctx.org.id)
            )
            is not None
        ):
            raise _duplicate_ref("field", body.ref)
        season = _season_row(session, ctx, body.season_ref)
        if season is None:
            raise ApiError(
                422,
                "unknown_season",
                f"Season '{body.season_ref}' is not visible to your organization.",
                details={"season_ref": body.season_ref},
            )
        comparison = geo.compare_area(body.declared_area_ac, geo_result.computed_area_ac)
        # Same-season active overlap review gate (ENGINES §1): intentional
        # overlap requires the explicit acknowledgement flag.
        overlap_refs = _overlaps_for_geometry(session, ctx.org.id, season.id, normalized)
        if overlap_refs and not body.accept_overlap:
            raise ApiError(
                409,
                "overlap_review_required",
                "This boundary overlaps active field(s) of the same season: "
                f"{', '.join(overlap_refs)}. Confirm the overlap is intentional to proceed.",
                details={"overlaps": overlap_refs},
            )
        field = Field(
            id=str(uuid.uuid4()),
            ref=body.ref,
            owner_org_id=ctx.org.id,
            season_id=season.id,
            name=body.name,
            crop_code=body.crop_code,
            declared_area_ac=body.declared_area_ac,
            area_source="DECLARED",
            computed_area_ac=geo_result.computed_area_ac,
            area_comparison=comparison["status"],
            state="ACTIVE",
            state_version=1,
            geometry_json=json.dumps(normalized),
            region_id=season.region_id,
            origin="DERIVED",
            source_ref="api:user-entry",
            demo=_is_demo(request),
        )
        session.add(field)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.field.created",
            resource_type="field",
            resource_ref=field.ref,
            resource_version=1,
            payload={"crop": field.crop_code, "area_status": comparison["status"]},
        )
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise _duplicate_ref("field", body.ref) from None
        item = _field_item(
            field,
            ctx.org,
            season,
            readiness=None,
            overlap_with=overlap_refs,
        )
    return item


@router.patch("/fields/{field_id}")
def update_field(
    field_id: str,
    body: FieldPatchBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    factory = request.app.state.session_factory
    with factory() as session:
        row = _field_row(session, ctx, field_id)
        if row is None:
            raise ApiError(404, "not_found", "Field not found.")
        field, org, season = row
        if body.expected_version != field.state_version:
            raise ApiError(
                409,
                "stale_version",
                "This field changed since you loaded it; reload and retry.",
                details={"expected_version": body.expected_version, "current": field.state_version},
            )
        changed: list[str] = []
        # Geometry changes are validated up front (before any state is
        # applied) so an invalid update never mutates the row.
        new_geometry: dict | None = None
        geo_result: geo.GeometryResult | None = None
        if body.geometry is not None:
            new_geometry, geo_result = _validate_and_prepare_geometry(body.geometry, body.crs)
        if body.state is not None:
            if body.state not in FIELD_STATES:
                raise ApiError(
                    422,
                    "validation",
                    f"state must be one of {sorted(FIELD_STATES)}.",
                    details={"state": body.state},
                )
            if body.state == "ARCHIVED":
                if session.scalar(
                    select(WorkTask.id).where(
                        WorkTask.field_id == field.id,
                        WorkTask.status != "DONE",
                    )
                ):
                    raise ApiError(
                        409,
                        "field_has_open_work",
                        "Archive is refused while the field has unfinished work tasks; "
                        "finish or remove them first (deletion history guard).",
                        details={"field": field.ref},
                    )
            if body.state == "ACTIVE" and field.state != "ACTIVE":
                # Reactivation applies the same same-season overlap review
                # gate as a new boundary (review-01 Task 1): an archived
                # field cannot slip back into the active set over an overlap
                # without acknowledgement.
                stored = _field_geometry(field)
                if stored is not None:
                    reactivation_refs = _overlaps_for_geometry(
                        session, ctx.org.id, field.season_id, stored, exclude_ref=field.ref
                    )
                    if reactivation_refs and not body.accept_overlap:
                        raise ApiError(
                            409,
                            "overlap_review_required",
                            "Reactivating this field overlaps active field(s) of the same "
                            f"season: {', '.join(reactivation_refs)}. Confirm the overlap is "
                            "intentional to proceed.",
                            details={"overlaps": reactivation_refs},
                        )
            field.state = body.state
            changed.append("state")
        if body.name is not None:
            field.name = body.name
            changed.append("name")
        if body.crop_code is not None:
            field.crop_code = body.crop_code
            changed.append("crop_code")
        if body.declared_area_ac is not None:
            field.declared_area_ac = body.declared_area_ac
            field.area_source = "DECLARED"
            changed.append("declared_area_ac")
        if new_geometry is not None:
            overlap_refs = _overlaps_for_geometry(
                session, ctx.org.id, field.season_id, new_geometry, exclude_ref=field.ref
            )
            if overlap_refs and not body.accept_overlap:
                raise ApiError(
                    409,
                    "overlap_review_required",
                    "The new boundary overlaps active field(s) of the same season: "
                    f"{', '.join(overlap_refs)}. Confirm the overlap is intentional to proceed.",
                    details={"overlaps": overlap_refs},
                )
            field.geometry_json = json.dumps(new_geometry)
            # The boundary change persists its OWN computed acreage —
            # a stale value from the old boundary must never survive
            # (review-01 Task 1).
            assert geo_result is not None
            field.computed_area_ac = geo_result.computed_area_ac
            changed.append("geometry")
        # After all edits, the comparison uses the FINAL declared and
        # computed values; a field gaining its first geometry moves from
        # DECLARED_ONLY to a real comparison, and a geometry-free field
        # stays honestly DECLARED_ONLY.
        if body.declared_area_ac is not None or new_geometry is not None:
            if field.computed_area_ac is not None:
                comparison = geo.compare_area(
                    float(field.declared_area_ac), float(field.computed_area_ac)
                )
                field.area_comparison = comparison["status"]
            else:
                field.area_comparison = "DECLARED_ONLY"
        if not changed:
            raise ApiError(422, "validation", "Nothing to update.")
        field.state_version += 1
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.field.updated",
            resource_type="field",
            resource_ref=field.ref,
            resource_version=field.state_version,
            payload={"changed": changed},
        )
        session.commit()
        overlaps = _overlap_map(session, ctx.org.id)
        item = _field_item(
            field,
            org,
            season,
            readiness=_latest_readiness(session, field.id),
            overlap_with=overlaps.get(field.ref),
        )
    return item


def _overlaps_for_geometry(
    session, org_id: str, season_id: str, geometry: dict, exclude_ref: str | None = None
) -> list[str]:
    """Active same-season fields overlapping the given geometry."""
    others = list(
        session.scalars(
            select(Field).where(
                Field.owner_org_id == org_id,
                Field.state == "ACTIVE",
                Field.season_id == season_id,
            )
        )
    )
    refs = []
    for other in others:
        if exclude_ref and other.ref == exclude_ref:
            continue
        other_geometry = _field_geometry(other)
        if other_geometry is None:
            continue
        if geo.geometries_overlap(geometry, other_geometry):
            refs.append(other.ref)
    return sorted(refs)


# ---------------------------------------------------------------------------
# Readiness
# ---------------------------------------------------------------------------


@router.get("/fields/{field_id}/readiness")
def list_readiness(
    field_id: str,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    factory = request.app.state.session_factory
    with factory() as session:
        row = _field_row(session, ctx, field_id)
        if row is None:
            raise ApiError(404, "not_found", "Field not found.")
        records = list(
            session.scalars(
                select(CropReadiness)
                .where(CropReadiness.field_id == row[0].id)
                .order_by(CropReadiness.observed_at.desc())
            )
        )
        items = [_readiness_item(rec) for rec in records]
    return {"items": items, "meta": {"field_ref": row[0].ref, "count": len(items)}}


@router.post("/fields/{field_id}/readiness")
def record_readiness(
    field_id: str,
    body: ReadinessBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Record a human-confirmed readiness observation (CONTRACTS §2 —
    readiness is confirmed or validated-rule based, never assumed).

    Review-01 Task 3: this P02 endpoint shares the exact readiness
    lifecycle with the P03 signals endpoint — one small shared function
    records the observation, invalidates the field's prior window
    assessments (stale, preserved, traceable) and emits the same
    transactional farm.readiness.updated event."""
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    if body.status not in READINESS_STATUSES:
        raise ApiError(
            422,
            "validation",
            f"status must be one of {sorted(READINESS_STATUSES)}.",
            details={"status": body.status},
        )
    factory = request.app.state.session_factory
    with factory() as session:
        row = _field_row(session, ctx, field_id)
        if row is None:
            raise ApiError(404, "not_found", "Field not found.")
        field = row[0]
        observed = _parse_utc(body.observed_at, "observed_at") if body.observed_at else utcnow()
        # Imported here (not at module level) to keep the farm→signals
        # dependency explicit and avoid an import cycle with
        # signals/router.py, which reuses this module's helpers.
        from ..signals.readiness import record_readiness_and_invalidate

        outcome = record_readiness_and_invalidate(
            session,
            org_id=ctx.org.id,
            field=field,
            user_id=ctx.user.id,
            status=body.status,
            moisture_pct=body.moisture_pct,
            notes=body.notes,
            observed_at=observed,
            demo=_is_demo(request),
            source_endpoint="farm",
        )
        session.commit()
        item = _readiness_item(outcome["record"])
    return item


# ---------------------------------------------------------------------------
# Summary (map + acreage + assets, P02 implementation item 2)
# ---------------------------------------------------------------------------


@router.get("/summary")
def farm_summary(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    from .models import FarmProfile, Machine, OperatorResource, StorageTransport, WorkTask

    factory = request.app.state.session_factory
    with factory() as session:
        profile = session.scalar(select(FarmProfile).where(FarmProfile.org_id == ctx.org.id))
        fields = list(session.scalars(select(Field).where(Field.owner_org_id == ctx.org.id)))
        active = [f for f in fields if f.state == "ACTIVE"]
        overlaps = _overlap_map(session, ctx.org.id)
        overlap_pairs = sorted({tuple(sorted((a, b))) for a, bs in overlaps.items() for b in bs})
        # Season-scoped acreage: totals are reported per season (a season is
        # the physical counting unit) plus an overall sum (review-01 Task 5).
        season_ids = {f.season_id for f in active}
        seasons_by_id = {
            s.id: s for s in session.scalars(select(Season).where(Season.id.in_(season_ids)))
        }
        by_season: dict[str, dict] = {}
        for f in active:
            season = seasons_by_id[f.season_id]
            entry = by_season.setdefault(
                season.ref,
                {
                    "season_ref": season.ref,
                    "year": season.year,
                    "fields": 0,
                    "declared_total_ac": 0.0,
                    "computed_total_ac": 0.0,
                    "review_count": 0,
                },
            )
            entry["fields"] += 1
            entry["declared_total_ac"] = round(
                entry["declared_total_ac"] + float(f.declared_area_ac), 2
            )
            if f.computed_area_ac is not None:
                entry["computed_total_ac"] = round(
                    entry["computed_total_ac"] + float(f.computed_area_ac), 2
                )
            if f.area_comparison == "REVIEW_REQUIRED":
                entry["review_count"] += 1
        machines = list(session.scalars(select(Machine).where(Machine.org_id == ctx.org.id)))
        operators = list(
            session.scalars(select(OperatorResource).where(OperatorResource.org_id == ctx.org.id))
        )
        storage = list(
            session.scalars(select(StorageTransport).where(StorageTransport.org_id == ctx.org.id))
        )
        tasks = list(session.scalars(select(WorkTask).where(WorkTask.org_id == ctx.org.id)))
        by_status = dict.fromkeys(("PENDING", "IN_PROGRESS", "DONE"), 0)
        for t in tasks:
            by_status[t.status] = by_status.get(t.status, 0) + 1
        latest_ingested = max((as_utc(f.created_at) for f in fields if f.created_at), default=None)
        summary = {
            "org_ref": ctx.org.ref,
            "display_timezone": profile.timezone if profile else "UTC",
            "acreage": {
                "declared_total_ac": round(sum(float(f.declared_area_ac) for f in active), 2),
                "computed_total_ac": round(
                    sum(float(f.computed_area_ac) for f in active if f.computed_area_ac), 2
                ),
                "review_count": sum(1 for f in active if f.area_comparison == "REVIEW_REQUIRED"),
                "area_unit": profile.area_unit if profile else "ac",
                # Season scope: a farm's totals are the sum over its seasons.
                "by_season": sorted(by_season.values(), key=lambda e: e["season_ref"]),
                # Overlap honesty (review-01 Task 5): the totals above sum
                # each active field once but do NOT deduplicate overlapping
                # boundaries — a unique physical acreage cannot be computed
                # while an overlap is unresolved, so the limitation is
                # exposed instead of a made-up number.
                "overlap_unresolved": bool(overlap_pairs),
                "counting_note": (
                    "Totals sum each active field once per season; overlapping boundaries "
                    "are not deduplicated. Resolve the flagged overlaps for a unique "
                    "physical acreage."
                    if overlap_pairs
                    else "Totals sum each active field once per season; no active overlaps."
                ),
            },
            "fields": {
                "active": len(active),
                "archived": len(fields) - len(active),
                "overlap_pairs": [
                    {
                        "fields": list(pair),
                        "message": "Same-season active fields overlap; "
                        "acreage totals count each field once — review whether this is intended.",
                    }
                    for pair in overlap_pairs
                ],
            },
            "assets": {
                "machines": len(machines),
                "machines_active": sum(1 for m in machines if m.status == "ACTIVE"),
                "operators": len(operators),
                "storage": len(storage),
                "storage_capacity_tonnes": round(
                    sum(float(s.capacity_tonnes) for s in storage if s.kind == "STORAGE"), 2
                ),
            },
            "tasks": {
                "pending": by_status.get("PENDING", 0),
                "in_progress": by_status.get("IN_PROGRESS", 0),
                "done": by_status.get("DONE", 0),
                "remaining_area_ac": round(
                    sum(float(t.remaining_area_ac) for t in tasks if t.status != "DONE"), 2
                ),
            },
            "freshness": {
                "latest_ingested_at": as_utc(latest_ingested).isoformat()
                if latest_ingested
                else None,
                "source": DEMO_SEED_SOURCE,
            },
        }
    return summary
