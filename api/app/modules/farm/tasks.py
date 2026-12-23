"""Farm work task endpoints (P02) — explicit windows and completion state.

No negative area, no over-completion, no completion beyond the required
acreage (CONTRACTS §2). Status transitions are explicit; completion is
recorded as an increment with the remaining acreage recomputed server-side.
"""

import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from pydantic import Field as PydField
from sqlalchemy import select, update

from ...auth_deps import AuthContext, check_permission, get_auth_context, verify_csrf
from ...clock import as_utc
from ...errors import ApiError
from .events import emit_domain_event
from .models import Field, WorkTask
from .resources import _commit_or_conflict, _version_guard
from .router import _duplicate_ref, _field_row, _is_demo, _parse_utc, _require_farm_org

router = APIRouter(prefix="/farm", tags=["farm-tasks"])

TASK_STATUSES = {"PENDING", "IN_PROGRESS", "DONE"}


class TaskBody(BaseModel):
    ref: str = PydField(min_length=1, max_length=64)
    field_ref: str = PydField(min_length=1, max_length=64)
    operation: str = PydField(default="HARVEST", max_length=32)
    required_area_ac: float = PydField(gt=0, allow_inf_nan=False)
    window_start_at: str | None = None
    window_end_at: str | None = None
    required_capability: str = PydField(default="HARVEST", max_length=32)
    priority: int = PydField(default=1, ge=1, le=10)
    readiness: str = "UNKNOWN"


class TaskPatchBody(BaseModel):
    status: str | None = None
    completed_area_ac: float | None = PydField(default=None, ge=0, allow_inf_nan=False)
    priority: int | None = PydField(default=None, ge=1, le=10)
    expected_version: int


def _task_item(session, task: WorkTask) -> dict:
    field = session.get(Field, task.field_id)
    return {
        "id": task.id,
        "ref": task.ref,
        "field_ref": field.ref if field else None,
        "operation": task.operation,
        "required_area_ac": float(task.required_area_ac),
        "remaining_area_ac": float(task.remaining_area_ac),
        "area_unit": "ac",
        "readiness": task.readiness,
        "window_start_at": as_utc(task.window_start_at).isoformat()
        if task.window_start_at
        else None,
        "window_end_at": as_utc(task.window_end_at).isoformat() if task.window_end_at else None,
        "required_capability": task.required_capability,
        "priority": task.priority,
        "status": task.status,
        "state_version": task.state_version,
        "provenance": {
            "origin": task.origin,
            "source": task.source_ref,
            "ingested_at": as_utc(task.created_at).isoformat(),
            "demo": task.origin == "SYNTHETIC",
        },
    }


@router.get("/tasks")
def list_tasks(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    status: str | None = None,
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    if status is not None and status not in TASK_STATUSES:
        raise ApiError(422, "validation", f"status must be one of {sorted(TASK_STATUSES)}.")
    factory = request.app.state.session_factory
    with factory() as session:
        query = (
            select(WorkTask)
            .where(WorkTask.org_id == ctx.org.id)
            .order_by(WorkTask.priority, WorkTask.ref)
        )
        if status:
            query = query.where(WorkTask.status == status)
        rows = list(session.scalars(query))
        items = [_task_item(session, t) for t in rows]
    return {"items": items, "meta": {"count": len(items), "org_ref": ctx.org.ref}}


@router.post("/tasks")
def create_task(
    body: TaskBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    if body.readiness not in ("READY", "NOT_READY", "UNKNOWN"):
        raise ApiError(
            422,
            "validation",
            "readiness must be READY, NOT_READY or UNKNOWN.",
            details={"readiness": body.readiness},
        )
    start = _parse_utc(body.window_start_at, "window_start_at") if body.window_start_at else None
    end = _parse_utc(body.window_end_at, "window_end_at") if body.window_end_at else None
    if start and end and end <= start:
        raise ApiError(
            422,
            "validation",
            "Task window end must be after start.",
            details={"window_end_at": "end_before_start"},
        )
    factory = request.app.state.session_factory
    with factory() as session:
        row = _field_row(session, ctx, body.field_ref)
        if row is None:
            raise ApiError(
                422,
                "unknown_field",
                f"Field '{body.field_ref}' is not one of your organization's fields.",
                details={"field_ref": body.field_ref},
            )
        field = row[0]
        if field.state != "ACTIVE":
            raise ApiError(
                409,
                "field_not_active",
                "Work can only be planned for active fields.",
                details={"field_ref": field.ref},
            )
        existing = session.scalar(
            select(WorkTask).where(WorkTask.org_id == ctx.org.id, WorkTask.ref == body.ref)
        )
        if existing is not None:
            raise _duplicate_ref("task", body.ref)
        task = WorkTask(
            id=str(uuid.uuid4()),
            org_id=ctx.org.id,
            field_id=field.id,
            ref=body.ref,
            operation=body.operation,
            required_area_ac=body.required_area_ac,
            remaining_area_ac=body.required_area_ac,
            readiness=body.readiness,
            window_start_at=start,
            window_end_at=end,
            required_capability=body.required_capability,
            priority=body.priority,
            status="PENDING",
            origin="DERIVED",
            source_ref="api:user-entry",
            demo=_is_demo(request),
        )
        session.add(task)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.task.created",
            resource_type="task",
            resource_ref=task.ref,
            payload={"field": field.ref, "required_area_ac": body.required_area_ac},
        )
        _commit_or_conflict(session, "task", body.ref)
        return _task_item(session, task)


@router.patch("/tasks/{task_ref}")
def update_task(
    task_ref: str,
    body: TaskPatchBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Status transitions and completion increments.

    Completion is additive and validated (no negative amounts, no
    over-completion; DONE derives from remaining == 0 and never goes
    backwards). The write itself is an atomic compare-and-swap on
    state_version (review-01 Task 5): two concurrent updates presenting the
    same version cannot both succeed — the database rejects the loser.
    """
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    factory = request.app.state.session_factory
    with factory() as session:
        task = session.scalar(
            select(WorkTask).where(WorkTask.ref == task_ref, WorkTask.org_id == ctx.org.id)
        )
        if task is None:
            raise ApiError(404, "not_found", "Task not found.")
        _version_guard(task.state_version, body.expected_version)
        changed = []
        if body.priority is not None:
            task.priority = body.priority
            changed.append("priority")
        if body.status is not None:
            if body.status not in TASK_STATUSES:
                raise ApiError(
                    422,
                    "validation",
                    f"status must be one of {sorted(TASK_STATUSES)}.",
                    details={"status": body.status},
                )
            if body.status == "DONE" and float(task.remaining_area_ac) > 0:
                raise ApiError(
                    409,
                    "incomplete_task",
                    "A task with remaining acreage cannot be marked DONE; "
                    "record completion instead.",
                    details={"remaining_area_ac": float(task.remaining_area_ac)},
                )
            # Explicit forward-only transition map (review-01 Task 5): a
            # completed task cannot quietly become pending again.
            allowed = {"PENDING": {"IN_PROGRESS"}, "IN_PROGRESS": {"DONE"}}
            if body.status != task.status and body.status not in allowed.get(task.status, set()):
                raise ApiError(
                    409,
                    "invalid_transition",
                    f"A {task.status} task cannot move to {body.status}.",
                )
            task.status = body.status
            changed.append("status")
        if body.completed_area_ac is not None:
            if body.completed_area_ac == 0:
                raise ApiError(
                    422,
                    "validation",
                    "completed_area_ac must be positive to record progress.",
                )
            if body.completed_area_ac > float(task.remaining_area_ac):
                raise ApiError(
                    409,
                    "over_completion",
                    "Completion exceeds the remaining acreage — no over-completion.",
                    details={
                        "completed_area_ac": body.completed_area_ac,
                        "remaining_area_ac": float(task.remaining_area_ac),
                    },
                )
            task.remaining_area_ac = float(task.remaining_area_ac) - body.completed_area_ac
            changed.append("completed_area_ac")
            if task.remaining_area_ac == 0:
                task.status = "DONE"
                changed.append("status")
            elif task.status == "PENDING":
                task.status = "IN_PROGRESS"
                changed.append("status")
        if not changed:
            raise ApiError(422, "validation", "Nothing to update.")

        # Atomic update guarded by the version the caller presented: if a
        # concurrent writer committed first, exactly zero rows match and
        # this request loses — no lost update is possible.
        result = session.execute(
            update(WorkTask)
            .where(
                WorkTask.id == task.id,
                WorkTask.state_version == body.expected_version,
            )
            .values(
                priority=task.priority,
                status=task.status,
                remaining_area_ac=task.remaining_area_ac,
                state_version=body.expected_version + 1,
            )
        )
        if result.rowcount != 1:
            session.rollback()
            raise ApiError(
                409,
                "stale_version",
                "This task changed since you loaded it; reload and retry.",
                details={"expected_version": body.expected_version},
            )
        task.state_version = body.expected_version + 1
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.task.updated",
            resource_type="task",
            resource_ref=task.ref,
            resource_version=task.state_version,
            payload={"changed": changed, "remaining_area_ac": float(task.remaining_area_ac)},
        )
        session.commit()
        return _task_item(session, task)
