"""Farm resource endpoints — machines, operators, availability, storage (P02).

FARM-03 resource model: capabilities, rates and limits with explicit units;
unavailable or incomplete resources are labeled, never silently assumed
(CONTRACTS §2). All handlers are org-scoped exactly like the field router;
writes require farm.manage + CSRF and emit domain events for the planner.
"""

import json
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from pydantic import Field as PydField
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...auth_deps import AuthContext, check_permission, get_auth_context, verify_csrf
from ...clock import as_utc
from ...errors import ApiError
from .events import emit_domain_event
from .models import Machine, OperatorResource, ResourceAvailability, StorageTransport
from .router import _duplicate_ref, _is_demo, _require_farm_org

router = APIRouter(prefix="/farm", tags=["farm-resources"])

RESOURCE_TYPES = {"MACHINE", "OPERATOR"}
RESOURCE_KINDS = {"STORAGE", "TRANSPORT"}


class MachineBody(BaseModel):
    ref: str = PydField(min_length=1, max_length=64)
    name: str = PydField(min_length=1, max_length=200)
    equipment_type: str = PydField(min_length=1, max_length=64)
    capabilities: list[str] = PydField(min_length=1)
    rate_ac_per_h: float = PydField(gt=0, allow_inf_nan=False)


class MachinePatchBody(BaseModel):
    name: str | None = None
    status: str | None = None
    rate_ac_per_h: float | None = PydField(default=None, gt=0, allow_inf_nan=False)
    expected_version: int


class OperatorBody(BaseModel):
    ref: str = PydField(min_length=1, max_length=64)
    name: str = PydField(min_length=1, max_length=200)
    capabilities: list[str] = PydField(min_length=1)
    max_scheduled_hours: float = PydField(gt=0, le=24, allow_inf_nan=False)


class OperatorPatchBody(BaseModel):
    name: str | None = None
    status: str | None = None
    max_scheduled_hours: float | None = PydField(default=None, gt=0, le=24, allow_inf_nan=False)
    expected_version: int


class AvailabilityBody(BaseModel):
    resource_type: str
    resource_ref: str
    start_at: str
    end_at: str
    status: str = "AVAILABLE"
    cause: str | None = PydField(default=None, max_length=200)


class StorageBody(BaseModel):
    ref: str = PydField(min_length=1, max_length=64)
    kind: str
    name: str = PydField(min_length=1, max_length=200)
    capacity_tonnes: float = PydField(gt=0, allow_inf_nan=False)
    assumptions: str | None = None


class StoragePatchBody(BaseModel):
    name: str | None = None
    status: str | None = None
    capacity_tonnes: float | None = PydField(default=None, gt=0, allow_inf_nan=False)
    expected_version: int


def _parse_utc(value: str, field_name: str):
    from .router import _parse_utc as parse  # single implementation

    return parse(value, field_name)


def _machine_item(machine: Machine) -> dict:
    return {
        "id": machine.id,
        "ref": machine.ref,
        "name": machine.name,
        "equipment_type": machine.equipment_type,
        "capabilities": json.loads(machine.capabilities_json),
        "rate_ac_per_h": float(machine.rate_ac_per_h),
        "rate_unit": machine.rate_unit,
        "status": machine.status,
        "state_version": machine.state_version,
        "provenance": {
            "origin": machine.origin,
            "source": machine.source_ref,
            "ingested_at": as_utc(machine.created_at).isoformat(),
            "demo": machine.origin == "SYNTHETIC",
        },
    }


def _operator_item(operator: OperatorResource) -> dict:
    return {
        "id": operator.id,
        "ref": operator.ref,
        "name": operator.name,
        "capabilities": json.loads(operator.capabilities_json),
        "max_scheduled_hours": float(operator.max_scheduled_hours),
        "hours_unit": "h",
        "status": operator.status,
        "state_version": operator.state_version,
        "provenance": {
            "origin": operator.origin,
            "source": operator.source_ref,
            "ingested_at": as_utc(operator.created_at).isoformat(),
            "demo": operator.origin == "SYNTHETIC",
        },
    }


def _availability_item(row: ResourceAvailability) -> dict:
    return {
        "id": row.id,
        "resource_type": row.resource_type,
        "resource_ref": row.resource_ref,
        "start_at": as_utc(row.start_at).isoformat(),
        "end_at": as_utc(row.end_at).isoformat(),
        "status": row.status,
        "cause": row.cause,
        "source": row.source,
        "state_version": row.state_version,
    }


def _storage_item(row: StorageTransport) -> dict:
    return {
        "id": row.id,
        "ref": row.ref,
        "kind": row.kind,
        "name": row.name,
        "capacity_tonnes": float(row.capacity_tonnes),
        "capacity_unit": "t",
        "status": row.status,
        "assumptions": row.assumptions,
        "state_version": row.state_version,
    }


def _version_guard(current: int, expected: int) -> None:
    if expected != current:
        raise ApiError(
            409,
            "stale_version",
            "This record changed since you loaded it; reload and retry.",
            details={"expected_version": expected, "current": current},
        )


def _commit_or_conflict(session, kind: str, ref: str) -> None:
    """Commit, translating a unique-index race into the duplicate 409 —
    the database boundary decides concurrent duplicate creation
    (review-01 Task 4)."""
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise _duplicate_ref(kind, ref) from None


# ---------------------------------------------------------------------------
# Machines
# ---------------------------------------------------------------------------


@router.get("/machines")
def list_machines(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    factory = request.app.state.session_factory
    with factory() as session:
        rows = list(
            session.scalars(
                select(Machine).where(Machine.org_id == ctx.org.id).order_by(Machine.ref)
            )
        )
        items = [_machine_item(m) for m in rows]
    return {"items": items, "meta": {"count": len(items), "org_ref": ctx.org.ref}}


@router.post("/machines")
def create_machine(
    body: MachineBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    factory = request.app.state.session_factory
    with factory() as session:
        # Refs are scoped to the owning organization (review-01 Task 4).
        if (
            session.scalar(
                select(Machine).where(Machine.ref == body.ref, Machine.org_id == ctx.org.id)
            )
            is not None
        ):
            raise _duplicate_ref("machine", body.ref)
        machine = Machine(
            id=str(uuid.uuid4()),
            org_id=ctx.org.id,
            ref=body.ref,
            name=body.name,
            equipment_type=body.equipment_type,
            capabilities_json=json.dumps(sorted(set(body.capabilities))),
            rate_ac_per_h=body.rate_ac_per_h,
            origin="DERIVED",
            source_ref="api:user-entry",
            demo=_is_demo(request),
        )
        session.add(machine)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.resource.created",
            resource_type="machine",
            resource_ref=body.ref,
            payload={"equipment_type": body.equipment_type},
        )
        _commit_or_conflict(session, "machine", body.ref)
        return _machine_item(machine)


@router.patch("/machines/{machine_ref}")
def update_machine(
    machine_ref: str,
    body: MachinePatchBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    factory = request.app.state.session_factory
    with factory() as session:
        machine = session.scalar(
            select(Machine).where(Machine.ref == machine_ref, Machine.org_id == ctx.org.id)
        )
        if machine is None:
            raise ApiError(404, "not_found", "Machine not found.")
        _version_guard(machine.state_version, body.expected_version)
        changed = []
        if body.name is not None:
            machine.name = body.name
            changed.append("name")
        if body.status is not None:
            if body.status not in ("ACTIVE", "INACTIVE"):
                raise ApiError(
                    422,
                    "validation",
                    "status must be ACTIVE or INACTIVE.",
                    details={"status": body.status},
                )
            machine.status = body.status
            changed.append("status")
        if body.rate_ac_per_h is not None:
            machine.rate_ac_per_h = body.rate_ac_per_h
            changed.append("rate_ac_per_h")
        if not changed:
            raise ApiError(422, "validation", "Nothing to update.")
        machine.state_version += 1
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.resource.updated",
            resource_type="machine",
            resource_ref=machine.ref,
            resource_version=machine.state_version,
            payload={"changed": changed},
        )
        session.commit()
        return _machine_item(machine)


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------


@router.get("/operators")
def list_operators(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    factory = request.app.state.session_factory
    with factory() as session:
        rows = list(
            session.scalars(
                select(OperatorResource)
                .where(OperatorResource.org_id == ctx.org.id)
                .order_by(OperatorResource.ref)
            )
        )
        items = [_operator_item(o) for o in rows]
    return {"items": items, "meta": {"count": len(items), "org_ref": ctx.org.ref}}


@router.post("/operators")
def create_operator(
    body: OperatorBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    factory = request.app.state.session_factory
    with factory() as session:
        if (
            session.scalar(select(OperatorResource).where(OperatorResource.ref == body.ref))
            is not None
        ):
            raise ApiError(
                409,
                "duplicate_ref",
                f"Operator '{body.ref}' already exists.",
                details={"ref": body.ref},
            )
        operator = OperatorResource(
            id=str(uuid.uuid4()),
            org_id=ctx.org.id,
            ref=body.ref,
            name=body.name,
            capabilities_json=json.dumps(sorted(set(body.capabilities))),
            max_scheduled_hours=body.max_scheduled_hours,
            origin="DERIVED",
            source_ref="api:user-entry",
            demo=_is_demo(request),
        )
        session.add(operator)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.resource.created",
            resource_type="operator",
            resource_ref=body.ref,
        )
        _commit_or_conflict(session, "operator", body.ref)
        return _operator_item(operator)


@router.patch("/operators/{operator_ref}")
def update_operator(
    operator_ref: str,
    body: OperatorPatchBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    factory = request.app.state.session_factory
    with factory() as session:
        operator = session.scalar(
            select(OperatorResource).where(
                OperatorResource.ref == operator_ref, OperatorResource.org_id == ctx.org.id
            )
        )
        if operator is None:
            raise ApiError(404, "not_found", "Operator not found.")
        _version_guard(operator.state_version, body.expected_version)
        changed = []
        if body.name is not None:
            operator.name = body.name
            changed.append("name")
        if body.status is not None:
            if body.status not in ("ACTIVE", "INACTIVE"):
                raise ApiError(
                    422,
                    "validation",
                    "status must be ACTIVE or INACTIVE.",
                    details={"status": body.status},
                )
            operator.status = body.status
            changed.append("status")
        if body.max_scheduled_hours is not None:
            operator.max_scheduled_hours = body.max_scheduled_hours
            changed.append("max_scheduled_hours")
        if not changed:
            raise ApiError(422, "validation", "Nothing to update.")
        operator.state_version += 1
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.resource.updated",
            resource_type="operator",
            resource_ref=operator.ref,
            resource_version=operator.state_version,
            payload={"changed": changed},
        )
        session.commit()
        return _operator_item(operator)


# ---------------------------------------------------------------------------
# Availability intervals (explicit slots; overlaps rejected, not merged)
# ---------------------------------------------------------------------------


def _owned_resource(session, ctx: AuthContext, resource_type: str, resource_ref: str):
    """The referenced machine/operator must belong to the active org."""
    if resource_type == "MACHINE":
        return session.scalar(
            select(Machine).where(Machine.ref == resource_ref, Machine.org_id == ctx.org.id)
        )
    return session.scalar(
        select(OperatorResource).where(
            OperatorResource.ref == resource_ref, OperatorResource.org_id == ctx.org.id
        )
    )


@router.get("/availability")
def list_availability(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    resource_type: str | None = None,
    resource_ref: str | None = None,
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    factory = request.app.state.session_factory
    with factory() as session:
        query = (
            select(ResourceAvailability)
            .where(ResourceAvailability.org_id == ctx.org.id)
            .order_by(ResourceAvailability.start_at)
        )
        if resource_type:
            query = query.where(ResourceAvailability.resource_type == resource_type)
        if resource_ref:
            query = query.where(ResourceAvailability.resource_ref == resource_ref)
        rows = list(session.scalars(query))
        items = [_availability_item(r) for r in rows]
    return {"items": items, "meta": {"count": len(items), "org_ref": ctx.org.ref}}


@router.post("/availability")
def create_availability(
    body: AvailabilityBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    if body.resource_type not in RESOURCE_TYPES:
        raise ApiError(
            422,
            "validation",
            f"resource_type must be one of {sorted(RESOURCE_TYPES)}.",
            details={"resource_type": body.resource_type},
        )
    if body.status not in ("AVAILABLE", "UNAVAILABLE"):
        raise ApiError(
            422,
            "validation",
            "status must be AVAILABLE or UNAVAILABLE.",
            details={"status": body.status},
        )
    start = _parse_utc(body.start_at, "start_at")
    end = _parse_utc(body.end_at, "end_at")
    if end <= start:
        raise ApiError(
            422,
            "validation",
            "Availability end must be after start.",
            details={"end_at": "end_before_start"},
        )
    factory = request.app.state.session_factory
    with factory() as session:
        if _owned_resource(session, ctx, body.resource_type, body.resource_ref) is None:
            raise ApiError(
                404,
                "not_found",
                f"Your organization has no {body.resource_type.lower()} "
                f"resource '{body.resource_ref}'.",
            )
        existing = list(
            session.scalars(
                select(ResourceAvailability).where(
                    ResourceAvailability.org_id == ctx.org.id,
                    ResourceAvailability.resource_type == body.resource_type,
                    ResourceAvailability.resource_ref == body.resource_ref,
                )
            )
        )
        for row in existing:
            # Overlapping intervals must be reconciled explicitly by the
            # caller (CONTRACTS §2) — same status overlapping is a conflict.
            # DB datetimes come back naive (SQLite drops tz): normalize both
            # sides to aware UTC before comparing.
            if start < as_utc(row.end_at) and as_utc(row.start_at) < end:
                raise ApiError(
                    409,
                    "interval_overlap",
                    "This interval overlaps an existing interval for the same resource; "
                    "adjust the bounds or remove the old one first.",
                    details={
                        "conflicts_with": {
                            "id": row.id,
                            "start_at": as_utc(row.start_at).isoformat(),
                            "end_at": as_utc(row.end_at).isoformat(),
                        }
                    },
                )
        row = ResourceAvailability(
            id=str(uuid.uuid4()),
            org_id=ctx.org.id,
            resource_type=body.resource_type,
            resource_ref=body.resource_ref,
            start_at=start,
            end_at=end,
            status=body.status,
            cause=body.cause,
            origin="DERIVED",
            demo=_is_demo(request),
        )
        session.add(row)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.resource.updated",
            resource_type="availability",
            resource_ref=f"{body.resource_type}:{body.resource_ref}",
            payload={"start_at": start.isoformat(), "end_at": end.isoformat()},
        )
        session.commit()
        return _availability_item(row)


@router.delete("/availability/{availability_id}")
def delete_availability(
    availability_id: str,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    factory = request.app.state.session_factory
    with factory() as session:
        row = session.scalar(
            select(ResourceAvailability).where(
                ResourceAvailability.id == availability_id,
                ResourceAvailability.org_id == ctx.org.id,
            )
        )
        if row is None:
            raise ApiError(404, "not_found", "Availability interval not found.")
        session.delete(row)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.resource.updated",
            resource_type="availability",
            resource_ref=f"{row.resource_type}:{row.resource_ref}",
            payload={"removed_interval": row.id},
        )
        session.commit()
    return {"deleted": availability_id}


# ---------------------------------------------------------------------------
# Storage / transport constraints
# ---------------------------------------------------------------------------


@router.get("/storage")
def list_storage(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    factory = request.app.state.session_factory
    with factory() as session:
        rows = list(
            session.scalars(
                select(StorageTransport)
                .where(StorageTransport.org_id == ctx.org.id)
                .order_by(StorageTransport.ref)
            )
        )
        items = [_storage_item(r) for r in rows]
    return {"items": items, "meta": {"count": len(items), "org_ref": ctx.org.ref}}


@router.post("/storage")
def create_storage(
    body: StorageBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    if body.kind not in RESOURCE_KINDS:
        raise ApiError(
            422,
            "validation",
            f"kind must be one of {sorted(RESOURCE_KINDS)}.",
            details={"kind": body.kind},
        )
    factory = request.app.state.session_factory
    with factory() as session:
        if (
            session.scalar(select(StorageTransport).where(StorageTransport.ref == body.ref))
            is not None
        ):
            raise ApiError(
                409,
                "duplicate_ref",
                f"Storage/transport '{body.ref}' already exists.",
                details={"ref": body.ref},
            )
        row = StorageTransport(
            id=str(uuid.uuid4()),
            org_id=ctx.org.id,
            ref=body.ref,
            kind=body.kind,
            name=body.name,
            capacity_tonnes=body.capacity_tonnes,
            assumptions=body.assumptions,
            origin="DERIVED",
            source_ref="api:user-entry",
            demo=_is_demo(request),
        )
        session.add(row)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.resource.created",
            resource_type="storage",
            resource_ref=body.ref,
            payload={"kind": body.kind, "capacity_tonnes": body.capacity_tonnes},
        )
        session.commit()
        return _storage_item(row)


@router.patch("/storage/{storage_ref}")
def update_storage(
    storage_ref: str,
    body: StoragePatchBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    factory = request.app.state.session_factory
    with factory() as session:
        row = session.scalar(
            select(StorageTransport).where(
                StorageTransport.ref == storage_ref, StorageTransport.org_id == ctx.org.id
            )
        )
        if row is None:
            raise ApiError(404, "not_found", "Storage/transport record not found.")
        _version_guard(row.state_version, body.expected_version)
        changed = []
        if body.name is not None:
            row.name = body.name
            changed.append("name")
        if body.status is not None:
            if body.status not in ("ACTIVE", "INACTIVE"):
                raise ApiError(
                    422,
                    "validation",
                    "status must be ACTIVE or INACTIVE.",
                    details={"status": body.status},
                )
            row.status = body.status
            changed.append("status")
        if body.capacity_tonnes is not None:
            row.capacity_tonnes = body.capacity_tonnes
            changed.append("capacity_tonnes")
        if not changed:
            raise ApiError(422, "validation", "Nothing to update.")
        row.state_version += 1
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.resource.updated",
            resource_type="storage",
            resource_ref=row.ref,
            resource_version=row.state_version,
            payload={"changed": changed},
        )
        session.commit()
        return _storage_item(row)
