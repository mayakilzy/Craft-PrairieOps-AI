"""P04 planner API: plan generation, retrieval and candidate replanning.

Org-scoped on the farm portal. ``farm.read`` lists and inspects plans;
``farm.manage`` generates plans and forks replan candidates. Snapshots
are immutable; every generated plan records solver metadata, independent
verification, unmet reasons, assumptions and the honest blocking list
(unknown critical constraints prevent an execution-ready claim). Plan
generation and replanning emit ``plan.candidate.generated`` domain events
(CONTRACTS §5); no automatic approval, machinery control or booking.
"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel as PydModel
from pydantic import Field as PydField
from sqlalchemy import select

from ...auth_deps import AuthContext, check_permission, get_auth_context, verify_csrf
from ...clock import as_utc, utcnow
from ...errors import ApiError
from ..farm.events import emit_domain_event
from ..farm.router import _is_demo, _require_farm_org
from .engine import DEFAULT_MAX_ITERATIONS, DEFAULT_TIME_LIMIT_S, solve
from .lifecycle import detect_outdated, diff_plans, fork_snapshot, reconcile_with_live
from .models import PlanResult, PlanSnapshot
from .snapshot import SnapshotInvalid, build_farm_snapshot, normalize_case

router = APIRouter(prefix="/plans", tags=["plans"])

PLAN_TYPES = ("BASELINE", "IMPROVED", "REPLAN")


class GenerateBody(PydModel):
    source: str = PydField(default="FARM_DATA", pattern="^(FARM_DATA|CASE)$")
    # CASE source: an explicit scenario record (fixture shape).
    case: dict | None = None
    # FARM_DATA source: horizon and constraint inputs. Fail-closed
    # defaults — omitted constraints stay UNMODELED and block
    # execution-readiness (they never silently grant capacity).
    horizon_start: str | None = None
    horizon_hours: int = PydField(default=4, ge=1, le=48)
    slot_minutes: int = PydField(default=60, ge=15, le=240)
    operation: str | None = PydField(default=None, max_length=32)
    travel_setup_minutes: float | None = PydField(default=None, ge=0)
    yield_t_per_ac: float | None = PydField(default=None, gt=0)
    # Explicit, validated capacity inputs (pre-merge Maintenance C): the
    # honest way to model per-slot haul throughput and confirmed usable
    # (free) storage for operational planning. Omitted inputs stay
    # unmodeled or carry the recorded nominal-capacity assumption.
    haul_capacity_tonnes_per_slot: float | None = PydField(default=None, gt=0)
    usable_storage_tonnes: float | None = PydField(default=None, gt=0)
    time_limit_s: float = PydField(default=DEFAULT_TIME_LIMIT_S, gt=0, le=60)
    max_iterations: int = PydField(default=DEFAULT_MAX_ITERATIONS, ge=1, le=100000)


class ReplanBody(PydModel):
    # Typed replan changes (ENGINES §3.4) applied to a FORK of the plan's
    # immutable snapshot; recorded performed work is excluded from new
    # scheduling. The original snapshot and plan are never modified.
    machine_outages: list[dict] = PydField(default_factory=list)
    operator_unavailable: list[dict] = PydField(default_factory=list)
    readiness_changes: list[dict] = PydField(default_factory=list)
    window_changes: list[dict] = PydField(default_factory=list)
    performed_ac: dict[str, float] = PydField(default_factory=dict)
    additional_machines: list[dict] = PydField(default_factory=list)
    additional_operators: list[dict] = PydField(default_factory=list)
    # Explicit removal of the parent chain's hypothetical assumptions
    # (pre-merge Maintenance B) — without it they are retained until
    # resolved, so a scenario chain never silently becomes operational.
    discard_scenario_changes: bool = False
    time_limit_s: float = PydField(default=DEFAULT_TIME_LIMIT_S, gt=0, le=60)
    max_iterations: int = PydField(default=DEFAULT_MAX_ITERATIONS, ge=1, le=100000)


def _invalid(exc: SnapshotInvalid) -> ApiError:
    return ApiError(422, "invalid_input", exc.reason, details=exc.details)


def _load_plan(session, org_id: str, plan_id: str) -> tuple[PlanResult, PlanSnapshot]:
    plan = session.scalar(
        select(PlanResult).where(PlanResult.id == plan_id, PlanResult.org_id == org_id)
    )
    if plan is None:
        raise ApiError(404, "not_found", "Plan not found in your organization.")
    snap = session.get(PlanSnapshot, plan.snapshot_id)
    if snap is None or snap.org_id != org_id:
        raise ApiError(404, "not_found", "Snapshot for this plan is not visible.")
    return plan, snap


def _plan_row(
    plan: PlanResult,
    snap: PlanSnapshot,
    snapshot_json: dict,
    *,
    outdated_reasons: list[str] | None = None,
    detail: bool = False,
) -> dict:
    result = json.loads(plan.result_json)
    outdated = plan.outdated or bool(outdated_reasons)
    out = {
        "id": plan.id,
        "snapshot_id": snap.id,
        "version": plan.version,
        "plan_type": plan.plan_type,
        "status": plan.status,
        "created_at": as_utc(plan.created_at).isoformat(),
        "parent_plan_id": plan.parent_plan_id,
        "outdated": outdated,
        "outdated_reasons": outdated_reasons
        if outdated_reasons is not None
        else ([plan.outdated_reason] if plan.outdated_reason else []),
        "case_id": snap.case_id,
        "source": snap.source,
        "totals": result["totals"],
        "objective": result["objective"],
        "solver": result["solver"],
        "verification": result["verification"],
        # EFFECTIVE operational readiness (review-01 Task 4): an outdated
        # or expired plan never reports unqualified execution readiness.
        "execution_ready": bool(plan.execution_ready) and not outdated,
        "execution_ready_suppressed_by_outdated": outdated and bool(plan.execution_ready),
        "blocking": result["blocking"],
        "unknowns": snapshot_json.get("unknowns", []),
        "horizon": {
            "start": snapshot_json["horizon_start"],
            "end": snapshot_json["horizon_end"],
            "slot_minutes": snapshot_json["slot_minutes"],
            "slot_count": snapshot_json["slot_count"],
        },
        "signals_mode": snapshot_json.get("provenance", {}).get("signals_mode"),
    }
    if detail:
        out["assignments"] = result["assignments"]
        out["unmet"] = result["unmet"]
        out["assumptions"] = snapshot_json.get("assumptions", {})
        out["provenance"] = snapshot_json.get("provenance", {})
        out["skipped_tasks"] = snapshot_json.get("skipped_tasks", [])
        out["reconciliation"] = snapshot_json.get("reconciliation")
        out["baseline_summary"] = {
            "totals": result["baseline"]["totals"],
            "unmet": result["baseline"]["unmet"],
            "objective": result["baseline_objective"],
        }
        out["diff"] = result.get("diff")
        out["disruptions"] = snapshot_json.get("disruptions", [])
        out["tasks"] = [
            {
                "id": t["id"],
                "field_ref": t["field_ref"],
                "remaining_area_ac": t["remaining_area_ac"],
                "priority": t["priority"],
                "required_capability": t["required_capability"],
                "eligible_slots": t["eligible_slots"],
                "readiness": t["readiness"],
            }
            for t in snapshot_json["tasks"]
        ]
        out["machines"] = snapshot_json["machines"]
        out["operators"] = snapshot_json["operators"]
        # Schedule view: assignments grouped per slot for the timeline.
        by_slot: dict[int, list] = {}
        for a in result["assignments"]:
            by_slot.setdefault(a["slot"], []).append(a)
        out["schedule"] = [{"slot": slot, "assignments": by_slot[slot]} for slot in sorted(by_slot)]
    return out


def _persist_plan(
    session,
    *,
    org_id: str,
    user_id: str,
    snapshot: dict,
    result: dict,
    plan_type: str,
    parent_plan_id: str | None,
    demo: bool,
    case_id: str | None,
) -> tuple[PlanSnapshot, PlanResult]:
    snap = PlanSnapshot(
        id=f"snap-{uuid.uuid4()}",
        org_id=org_id,
        schema_version=snapshot["schema_version"],
        source=snapshot["source"],
        case_id=case_id,
        snapshot_json=json.dumps(snapshot, sort_keys=True),
        origin="DERIVED",
        demo=demo,
        created_by_user_id=user_id,
    )
    session.add(snap)
    session.flush()
    plan = PlanResult(
        id=f"plan-{uuid.uuid4()}",
        org_id=org_id,
        snapshot_id=snap.id,
        version=1,
        plan_type=plan_type,
        status=result["status"],
        result_json=json.dumps(result, sort_keys=True),
        execution_ready=bool(result["execution_ready"]),
        parent_plan_id=parent_plan_id,
        origin="DERIVED",
        demo=demo,
        created_by_user_id=user_id,
    )
    session.add(plan)
    return snap, plan


def _refresh_outdated(
    session, plan: PlanResult, snap: PlanSnapshot, signals_mode: str
) -> list[str]:
    """Data-driven freshness (CONTRACTS §5): drift between the captured
    source versions / window eligibility and the live rows marks the plan
    outdated; the first detection is persisted."""
    if plan.outdated:
        return [plan.outdated_reason or "outdated"]
    snapshot_json = json.loads(snap.snapshot_json)
    # Elapsed-time detection is tied to the plan's own scheduled slots
    # (pre-merge Maintenance A), not to an unrelated clock boundary.
    scheduled_slots = [a.get("slot") for a in json.loads(plan.result_json).get("assignments", [])]
    reasons = detect_outdated(
        session, snapshot_json, signals_mode=signals_mode, scheduled_slots=scheduled_slots
    )
    if reasons:
        plan.outdated = True
        plan.outdated_reason = "; ".join(reasons)[:200]
        plan.first_outdated_at = utcnow()
    return reasons


@router.post("/generate")
def generate_plan(
    body: GenerateBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Generate one plan candidate: build/validate the immutable
    snapshot, run the greedy baseline + bounded improvement, verify the
    result independently and persist both records. Nothing here approves
    or executes the plan."""
    check_permission(ctx, "farm.manage")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    if body.source == "CASE":
        if not isinstance(body.case, dict):
            raise ApiError(422, "invalid_input", "source CASE requires a case record.")
        try:
            snapshot = normalize_case(body.case, org_id=ctx.org.id)
        except SnapshotInvalid as exc:
            raise _invalid(exc) from None
    else:
        with factory() as session:
            try:
                snapshot = build_farm_snapshot(
                    session,
                    org_id=ctx.org.id,
                    signals_mode=settings.signals_mode,
                    horizon_start=body.horizon_start,
                    horizon_hours=body.horizon_hours,
                    slot_minutes=body.slot_minutes,
                    operation=body.operation,
                    travel_setup_minutes=body.travel_setup_minutes,
                    yield_t_per_ac=body.yield_t_per_ac,
                    usable_storage_tonnes=body.usable_storage_tonnes,
                    haul_capacity_tonnes_per_slot=body.haul_capacity_tonnes_per_slot,
                )
            except SnapshotInvalid as exc:
                raise _invalid(exc) from None
        if not snapshot["tasks"]:
            raise ApiError(
                422,
                "invalid_input",
                "No open work tasks with remaining acreage are visible to your organization.",
            )
    snapshot["provenance"]["demo"] = _is_demo(request)
    result = solve(snapshot, time_limit_s=body.time_limit_s, max_iterations=body.max_iterations)
    demo = _is_demo(request)
    with factory() as session:
        snap, plan = _persist_plan(
            session,
            org_id=ctx.org.id,
            user_id=ctx.user.id,
            snapshot=snapshot,
            result=result,
            plan_type="IMPROVED",
            parent_plan_id=None,
            demo=demo,
            case_id=snapshot.get("case_id"),
        )
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="plan.candidate.generated",
            resource_type="plan",
            resource_ref=plan.id,
            payload={
                "snapshot_id": snap.id,
                "status": result["status"],
                "fulfilled_ac": result["totals"]["fulfilled_ac"],
                "unmet_ac": result["totals"]["unmet_ac"],
                "solver": result["solver"]["name"],
                "solver_status": result["solver"]["status"],
                "source": snapshot["source"],
                "execution_ready": result["execution_ready"],
            },
            origin="DERIVED",
            demo=demo,
        )
        session.commit()
        return _plan_row(plan, snap, snapshot, outdated_reasons=[], detail=True)


@router.get("")
def list_plans(
    request: Request,
    limit: int = 50,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    """Plan candidates for the organization, newest first, with honest
    outdated markers (data-driven against the live farm/signals state)."""
    check_permission(ctx, "farm.read")
    _require_farm_org(ctx)
    limit = max(1, min(limit, 200))
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    now = utcnow()
    with factory() as session:
        plans = list(
            session.scalars(
                select(PlanResult)
                .where(PlanResult.org_id == ctx.org.id)
                .order_by(PlanResult.created_at.desc())
                .limit(limit)
            )
        )
        snaps = {
            s.id: s
            for s in session.scalars(
                select(PlanSnapshot).where(
                    PlanSnapshot.org_id == ctx.org.id,
                    PlanSnapshot.id.in_([p.snapshot_id for p in plans]),
                )
            )
        }
        items = []
        for p in plans:
            snap = snaps.get(p.snapshot_id)
            if snap is None:
                continue
            reasons = _refresh_outdated(session, p, snap, settings.signals_mode)
            items.append(
                _plan_row(
                    p,
                    snap,
                    json.loads(snap.snapshot_json),
                    outdated_reasons=reasons,
                )
            )
        session.commit()  # persist any first-time outdated markers
        return {"items": items, "now": now.isoformat()}


@router.get("/{plan_id}")
def get_plan(
    plan_id: str,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    """Full plan detail: schedule view, assignments, unmet reasons, solver
    and verification metadata, assumptions, unknowns and provenance."""
    check_permission(ctx, "farm.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    with factory() as session:
        plan, snap = _load_plan(session, ctx.org.id, plan_id)
        reasons = _refresh_outdated(session, plan, snap, settings.signals_mode)
        session.commit()  # persist a first-time outdated marker
        return _plan_row(
            plan, snap, json.loads(snap.snapshot_json), outdated_reasons=reasons, detail=True
        )


@router.post("/{plan_id}/replan")
def replan_plan(
    plan_id: str,
    body: ReplanBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Fork the plan's immutable snapshot, apply typed changes (outages,
    readiness, windows, recorded performed work, replacement resources),
    re-plan and return the candidate WITH a diff against the original
    plan. The original snapshot and plan stay untouched; completed work
    is never scheduled again."""
    check_permission(ctx, "farm.manage")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    demo = _is_demo(request)
    with factory() as session:
        plan, snap = _load_plan(session, ctx.org.id, plan_id)
        original_snapshot = json.loads(snap.snapshot_json)
        changes = body.model_dump(exclude={"time_limit_s", "max_iterations"})
        discard_scenario = bool(changes.pop("discard_scenario_changes", False))
        if not any(changes.values()) and not discard_scenario:
            raise ApiError(
                422,
                "invalid_input",
                "A replan needs at least one typed change (outage, readiness, window, "
                "performed work or replacement resources).",
            )
        try:
            if original_snapshot.get("source") == "FARM_DATA":
                # Review-01 Task 4 + pre-merge Maintenance B: reconcile
                # with the LIVE farm — current P02 remaining acreage and
                # availability, revalidated P03 windows, started/elapsed
                # slots excluded; performed acreage P02 already recorded
                # is never subtracted twice; the parent chain's unresolved
                # outages and hypothetical assumptions are carried (or
                # explicitly discarded).
                fork = reconcile_with_live(
                    session,
                    original_snapshot,
                    changes,
                    signals_mode=settings.signals_mode,
                    discard_scenario_changes=discard_scenario,
                )
            else:
                # CASE scenarios (reference fixtures, what-if analysis)
                # keep the pure immutable fork.
                fork = fork_snapshot(original_snapshot, changes)
        except SnapshotInvalid as exc:
            raise _invalid(exc) from None
        result = solve(fork, time_limit_s=body.time_limit_s, max_iterations=body.max_iterations)
        previous = json.loads(plan.result_json)
        result["diff"] = diff_plans(previous, result)
        new_snap, new_plan = _persist_plan(
            session,
            org_id=ctx.org.id,
            user_id=ctx.user.id,
            snapshot=fork,
            result=result,
            plan_type="REPLAN",
            parent_plan_id=plan.id,
            demo=demo,
            case_id=snap.case_id,
        )
        # The parent is superseded by this candidate (lifecycle flag —
        # the original stays fully readable and its snapshot immutable).
        if not plan.outdated:
            plan.outdated = True
            plan.outdated_reason = f"replanned:{new_plan.id}"
            plan.first_outdated_at = plan.first_outdated_at or utcnow()
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="plan.candidate.generated",
            resource_type="plan",
            resource_ref=new_plan.id,
            payload={
                "snapshot_id": new_snap.id,
                "parent_plan_id": plan.id,
                "status": result["status"],
                "fulfilled_ac": result["totals"]["fulfilled_ac"],
                "unmet_ac": result["totals"]["unmet_ac"],
                "changed_inputs": sorted(changes.keys() and [k for k, v in changes.items() if v]),
                "solver": result["solver"]["name"],
                "solver_status": result["solver"]["status"],
            },
            origin="DERIVED",
            demo=demo,
        )
        session.commit()
        return _plan_row(new_plan, new_snap, fork, outdated_reasons=[], detail=True)


@router.get("/snapshots/{snapshot_id}")
def get_snapshot(
    snapshot_id: str,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    """The immutable snapshot record (inputs, assumptions, unknowns,
    provenance and captured source versions) — org-scoped."""
    check_permission(ctx, "farm.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    with factory() as session:
        snap = session.scalar(
            select(PlanSnapshot).where(
                PlanSnapshot.id == snapshot_id, PlanSnapshot.org_id == ctx.org.id
            )
        )
        if snap is None:
            raise ApiError(404, "not_found", "Snapshot not found in your organization.")
        return {
            "id": snap.id,
            "schema_version": snap.schema_version,
            "source": snap.source,
            "case_id": snap.case_id,
            "created_at": as_utc(snap.created_at).isoformat(),
            "snapshot": json.loads(snap.snapshot_json),
        }
