"""P05 economics and decision API (ENGINES §§4–5, CONTRACTS §5).

Scenario branches fork immutable snapshots with typed what-if changes
(never mutating live or approved data); the comparator is pure Decimal
CAD arithmetic; approval requires an authorized farm manager, the exact
current candidate version, independent verification and current data,
with explicit acknowledgment for partial approvals; outcome observations
record actual work/cost evidence independently of modeled results.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel as PydModel
from pydantic import Field as PydField
from sqlalchemy import select as sa_select

from ...auth_deps import AuthContext, check_permission, get_auth_context, verify_csrf
from ...clock import as_utc, utcnow
from ...errors import ApiError
from ..farm.events import emit_domain_event
from ..farm.models import WorkTask
from ..farm.router import _is_demo, _require_farm_org
from ..planner.engine import solve
from ..planner.lifecycle import fork_snapshot
from ..planner.models import PlanResult, PlanSnapshot
from ..planner.router import _refresh_outdated
from ..planner.snapshot import SnapshotInvalid
from .comparator import EconomicsInvalid, compare_economics
from .models import DecisionRecord, OutcomeObservation, ScenarioBranch

router = APIRouter(prefix="/economics", tags=["economics"])
# Decision/outcome routes live at the API root (plan approval mirrors the
# P04 /plans namespace; decisions and outcomes are their own resources).
decision_router = APIRouter(tags=["decisions"])

EVIDENCE_TYPES = ("USER_ENTRY", "INVOICE", "SENSOR")


class CompareBody(PydModel):
    baseline: dict
    alternative: dict
    assumed_conditional_loss_cad_per_ac: float = PydField(gt=0)
    event_probability: float | None = PydField(default=None, ge=0, le=1)
    scenarios: list[dict] | None = None
    sensitivity_probabilities: list[float] | None = None
    other_costs_note: str | None = PydField(default=None, max_length=500)


class ScenarioBody(PydModel):
    name: str = PydField(min_length=1, max_length=200)
    base_plan_id: str = PydField(min_length=1, max_length=64)
    changes: dict = PydField(default_factory=dict)
    scope: str = PydField(default="PLANNER_WHAT_IF", max_length=32)


class ScenarioRenameBody(PydModel):
    name: str = PydField(min_length=1, max_length=200)
    expected_version: int = PydField(ge=1)


class ApproveBody(PydModel):
    expected_version: int = PydField(ge=1)
    partial: bool = False
    acknowledged_unmet: list[dict] = PydField(default_factory=list)
    rationale: str = PydField(default="", max_length=4000)


class WithdrawBody(PydModel):
    reason: str = PydField(min_length=1, max_length=2000)


class OutcomeBody(PydModel):
    plan_id: str | None = PydField(default=None, max_length=64)
    task_ref: str = PydField(min_length=1, max_length=64)
    completed_area_ac: float = PydField(ge=0)
    hours: float | None = PydField(default=None, ge=0)
    cost_cad: float | None = PydField(default=None, ge=0)
    evidence_type: str = PydField(default="USER_ENTRY", max_length=16)
    evidence_ref: str | None = PydField(default=None, max_length=500)
    observed_at: str | None = None
    correction_of_id: str | None = PydField(default=None, max_length=64)


def _invalid_economics(exc: EconomicsInvalid) -> ApiError:
    return ApiError(422, "invalid_input", exc.reason, details=exc.details)


def _scenario_row(branch: ScenarioBranch, *, detail: bool = False) -> dict:
    out = {
        "id": branch.id,
        "name": branch.name,
        "base_snapshot_id": branch.base_snapshot_id,
        "base_plan_id": branch.base_plan_id,
        "status": branch.status,
        "scope": branch.scope,
        "origin": branch.origin,
        "demo": branch.demo,
        "state_version": branch.state_version,
        "created_at": as_utc(branch.created_at).isoformat(),
    }
    if detail:
        out["changes"] = json.loads(branch.changes_json)
        out["result"] = json.loads(branch.result_json) if branch.result_json else None
        if out["result"]:
            out["result"]["modeled"] = True
            out["result"]["modeled_note"] = (
                "MODELED what-if output — not an approved or observed result"
            )
    return out


def _decision_row(decision: DecisionRecord, *, approver: str = "") -> dict:
    return {
        "id": decision.id,
        "plan_id": decision.plan_id,
        "plan_version": decision.plan_version,
        "snapshot_id": decision.snapshot_id,
        "status": decision.status,
        "partial": decision.partial,
        "acknowledged_unmet": json.loads(decision.acknowledged_unmet_json),
        "rationale": decision.rationale,
        "approved_by": approver,
        "approved_at": as_utc(decision.approved_at).isoformat(),
        "superseded_by_id": decision.superseded_by_id,
        "withdraw_reason": decision.withdraw_reason,
        "state_version": decision.state_version,
    }


def _outcome_row(outcome: OutcomeObservation) -> dict:
    return {
        "id": outcome.id,
        "plan_id": outcome.plan_id,
        "decision_id": outcome.decision_id,
        "task_ref": outcome.task_ref,
        "completed_area_ac": round(float(outcome.completed_area_ac), 2),
        "hours": round(float(outcome.hours), 2) if outcome.hours is not None else None,
        "cost_cad": round(float(outcome.cost_cad), 2) if outcome.cost_cad is not None else None,
        "evidence_type": outcome.evidence_type,
        "evidence_ref": outcome.evidence_ref,
        "observed_at": as_utc(outcome.observed_at).isoformat(),
        "correction_of_id": outcome.correction_of_id,
        "origin": outcome.origin,
        "demo": outcome.demo,
        "state_version": outcome.state_version,
    }


@router.post("/compare")
def compare(body: CompareBody, ctx: AuthContext = Depends(get_auth_context)):
    """Pure Decimal CAD comparator for one defined conditional loss
    event (or a validated mutually exclusive scenario set): expected
    loss, totals, MODELED advantage (never an observed saving),
    break-even and sensitivity with explicit assumptions."""
    check_permission(ctx, "farm.read")
    _require_farm_org(ctx)
    try:
        result = compare_economics(
            baseline=body.baseline,
            alternative=body.alternative,
            unit_loss_cad_per_ac=body.assumed_conditional_loss_cad_per_ac,
            event_probability=body.event_probability,
            scenarios=body.scenarios,
            sensitivity_probabilities=body.sensitivity_probabilities,
            other_costs_note=body.other_costs_note,
        )
    except EconomicsInvalid as exc:
        raise _invalid_economics(exc) from None
    return result


@router.post("/scenarios")
def create_scenario(
    body: ScenarioBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Create an immutable what-if branch referencing a plan's snapshot.
    The typed changes are validated (same vocabulary as replan forks);
    live or approved data is never mutated."""
    check_permission(ctx, "farm.manage")
    _require_farm_org(ctx)
    demo = _is_demo(request)
    factory = request.app.state.session_factory
    with factory() as session:
        plan = session.scalar(
            sa_select(PlanResult).where(
                PlanResult.id == body.base_plan_id, PlanResult.org_id == ctx.org.id
            )
        )
        if plan is None:
            raise ApiError(404, "not_found", "Base plan not found in your organization.")
        snap = session.get(PlanSnapshot, plan.snapshot_id)
        snapshot_json = json.loads(snap.snapshot_json)
        try:
            fork_snapshot(snapshot_json, body.changes)  # validation only
        except SnapshotInvalid as exc:
            raise ApiError(422, "invalid_input", exc.reason, details=exc.details) from None
        branch = ScenarioBranch(
            id=f"scen-{uuid.uuid4()}",
            org_id=ctx.org.id,
            name=body.name,
            base_snapshot_id=snap.id,
            base_plan_id=plan.id,
            changes_json=json.dumps(body.changes, sort_keys=True),
            status="SAVED",
            scope=body.scope,
            origin="SYNTHETIC",
            demo=demo,
            created_by_user_id=ctx.user.id,
        )
        session.add(branch)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="scenario.branch.created",
            resource_type="scenario",
            resource_ref=branch.id,
            payload={
                "name": body.name,
                "base_plan_id": plan.id,
                "base_snapshot_id": snap.id,
                "status": "SAVED",
            },
            origin="DERIVED",
            demo=demo,
        )
        session.commit()
        # The modeled run itself is deterministic and read-only: run it on
        # the validated fork, outside the branch transaction.
        fork = fork_snapshot(snapshot_json, body.changes)
        result = solve(fork, time_limit_s=5.0)
        result["modeled"] = True
        result["modeled_note"] = "MODELED what-if output — not approved, not observed"
        result["scenario_assumptions"] = body.changes
        branch.result_json = json.dumps(result, sort_keys=True)
        branch.state_version += 1
        session.commit()
        return _scenario_row(branch, detail=True)


@router.get("/scenarios")
def list_scenarios(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    check_permission(ctx, "farm.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    with factory() as session:
        rows = list(
            session.scalars(
                sa_select(ScenarioBranch)
                .where(ScenarioBranch.org_id == ctx.org.id, ScenarioBranch.status != "DISCARDED")
                .order_by(ScenarioBranch.created_at.desc())
            )
        )
        return {"items": [_scenario_row(r) for r in rows]}


@router.get("/scenarios/{scenario_id}")
def get_scenario(
    scenario_id: str, request: Request, ctx: AuthContext = Depends(get_auth_context)
) -> dict:
    check_permission(ctx, "farm.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    with factory() as session:
        branch = session.scalar(
            sa_select(ScenarioBranch).where(
                ScenarioBranch.id == scenario_id, ScenarioBranch.org_id == ctx.org.id
            )
        )
        if branch is None:
            raise ApiError(404, "not_found", "Scenario not found in your organization.")
        return _scenario_row(branch, detail=True)


@router.patch("/scenarios/{scenario_id}")
def rename_scenario(
    scenario_id: str,
    body: ScenarioRenameBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    check_permission(ctx, "farm.manage")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    with factory() as session:
        branch = session.scalar(
            sa_select(ScenarioBranch).where(
                ScenarioBranch.id == scenario_id, ScenarioBranch.org_id == ctx.org.id
            )
        )
        if branch is None:
            raise ApiError(404, "not_found", "Scenario not found in your organization.")
        if branch.status == "DISCARDED":
            raise ApiError(409, "conflict", "A discarded scenario cannot be renamed.")
        if branch.state_version != body.expected_version:
            raise ApiError(
                409,
                "version_conflict",
                "The scenario changed; reload and retry.",
                details={"expected_version": body.expected_version},
            )
        branch.name = body.name
        branch.state_version += 1
        session.commit()
        return _scenario_row(branch)


@router.post("/scenarios/{scenario_id}/discard")
def discard_scenario(
    scenario_id: str,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Discard a hypothetical branch: an explicit status change (the
    record stays for audit). The base plan/snapshot and all live data are
    untouched."""
    check_permission(ctx, "farm.manage")
    _require_farm_org(ctx)
    demo = _is_demo(request)
    factory = request.app.state.session_factory
    with factory() as session:
        branch = session.scalar(
            sa_select(ScenarioBranch).where(
                ScenarioBranch.id == scenario_id, ScenarioBranch.org_id == ctx.org.id
            )
        )
        if branch is None:
            raise ApiError(404, "not_found", "Scenario not found in your organization.")
        if branch.status == "DISCARDED":
            return _scenario_row(branch)
        branch.status = "DISCARDED"
        branch.state_version += 1
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="scenario.branch.discarded",
            resource_type="scenario",
            resource_ref=branch.id,
            payload={"name": branch.name, "base_plan_id": branch.base_plan_id},
            origin="DERIVED",
            demo=demo,
        )
        session.commit()
        return _scenario_row(branch)


def _approve_plan(request: Request, ctx: AuthContext, plan_id: str, body: ApproveBody) -> dict:
    """Authorized, version-specific plan approval (T05). Only the exact
    current, verified, execution-eligible candidate can be approved;
    partial approval requires the explicit unmet acknowledgment; unknown
    hard constraints block execution-ready approval."""
    check_permission(ctx, "farm.manage")
    _require_farm_org(ctx)
    demo = _is_demo(request)
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    with factory() as session:
        plan = session.scalar(
            sa_select(PlanResult).where(PlanResult.id == plan_id, PlanResult.org_id == ctx.org.id)
        )
        if plan is None:
            raise ApiError(404, "not_found", "Plan not found in your organization.")
        snap = session.get(PlanSnapshot, plan.snapshot_id)
        result = json.loads(plan.result_json)
        # exact current candidate version (stale approvals rejected)
        if plan.version != body.expected_version:
            raise ApiError(
                409,
                "version_conflict",
                "The plan moved on since this approval was drafted — review the current version.",
                details={
                    "expected_version": body.expected_version,
                    "current_version": plan.version,
                },
            )
        # freshness: current data required (hard verifier/current data)
        outdated_reasons = _refresh_outdated(session, plan, snap, settings.signals_mode)
        if outdated_reasons:
            raise ApiError(
                409,
                "plan_outdated",
                "The plan is outdated against current farm data — regenerate or "
                "replan before approving.",
                details={"outdated_reasons": outdated_reasons},
            )
        verification = result.get("verification", {})
        if not verification.get("verified"):
            raise ApiError(
                409, "plan_not_verified", "Only an independently verified plan can be approved."
            )
        blocking = verification.get("blocking", [])
        if blocking:
            raise ApiError(
                409,
                "unknown_hard_constraints",
                "Unknown hard constraints block execution-ready approval.",
                details={"blocking": blocking},
            )
        unmet = result.get("unmet", [])
        if unmet and not body.partial:
            raise ApiError(
                422,
                "partial_needs_acknowledgment",
                "This candidate leaves work unmet — approve partially with the "
                "explicit unmet acknowledgment.",
                details={"unmet": unmet},
            )
        if body.partial:
            acknowledged = {a.get("task_id"): a for a in body.acknowledged_unmet}
            for u in unmet:
                ack = acknowledged.get(u["task_id"])
                if ack is None or abs(float(ack.get("unmet_ac", -1)) - u["unmet_ac"]) > 0.01:
                    raise ApiError(
                        422,
                        "unmet_not_acknowledged",
                        "Every unmet task must be explicitly acknowledged with its exact acreage.",
                        details={"unmet": unmet},
                    )
        # supersede the previous active decision for this plan
        previous = session.scalar(
            sa_select(DecisionRecord).where(
                DecisionRecord.org_id == ctx.org.id,
                DecisionRecord.plan_id == plan.id,
                DecisionRecord.status == "ACTIVE",
            )
        )
        decision = DecisionRecord(
            id=f"dec-{uuid.uuid4()}",
            org_id=ctx.org.id,
            plan_id=plan.id,
            plan_version=plan.version,
            snapshot_id=snap.id,
            approved_by_user_id=ctx.user.id,
            approved_at=utcnow(),
            status="ACTIVE",
            partial=body.partial,
            acknowledged_unmet_json=json.dumps(unmet),
            rationale=body.rationale,
            origin="DERIVED",
            demo=demo,
        )
        if previous is not None:
            previous.status = "SUPERSEDED"
            previous.superseded_by_id = decision.id
            previous.state_version += 1
        session.add(decision)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="plan.approved",
            resource_type="plan",
            resource_ref=plan.id,
            resource_version=plan.version,
            payload={
                "decision_id": decision.id,
                "partial": body.partial,
                "acknowledged_unmet_tasks": [u["task_id"] for u in unmet],
                "fulfilled_ac": result["totals"]["fulfilled_ac"],
                "unmet_ac": result["totals"]["unmet_ac"],
            },
            origin="DERIVED",
            demo=demo,
        )
        session.commit()
        return _decision_row(decision, approver=ctx.user.display_name or ctx.user.ref)


def _list_decisions(request: Request, ctx: AuthContext) -> dict:
    check_permission(ctx, "farm.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    with factory() as session:
        rows = list(
            session.scalars(
                sa_select(DecisionRecord)
                .where(DecisionRecord.org_id == ctx.org.id)
                .order_by(DecisionRecord.approved_at.desc())
            )
        )
        return {"items": [_decision_row(r) for r in rows]}


def _withdraw_decision(
    request: Request, ctx: AuthContext, decision_id: str, body: WithdrawBody
) -> dict:
    check_permission(ctx, "farm.manage")
    _require_farm_org(ctx)
    demo = _is_demo(request)
    factory = request.app.state.session_factory
    with factory() as session:
        decision = session.scalar(
            sa_select(DecisionRecord).where(
                DecisionRecord.id == decision_id, DecisionRecord.org_id == ctx.org.id
            )
        )
        if decision is None:
            raise ApiError(404, "not_found", "Decision not found in your organization.")
        if decision.status != "ACTIVE":
            raise ApiError(
                409,
                "conflict",
                f"Only an ACTIVE decision can be withdrawn (now {decision.status}).",
            )
        decision.status = "WITHDRAWN"
        decision.withdraw_reason = body.reason
        decision.state_version += 1
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="plan.decision.withdrawn",
            resource_type="decision",
            resource_ref=decision.id,
            payload={"plan_id": decision.plan_id, "reason": body.reason},
            origin="DERIVED",
            demo=demo,
        )
        session.commit()
        return _decision_row(decision)


def _record_outcome(request: Request, ctx: AuthContext, body: OutcomeBody) -> dict:
    """Record one ACTUAL observation (completed area, hours, cost) with
    evidence type and provenance. Aggregate limits validated (no double
    counting beyond the task's area); corrections are new versions.
    Modeled results stay separate — nothing here is treated as proof of
    causal savings."""
    check_permission(ctx, "farm.manage")
    _require_farm_org(ctx)
    demo = _is_demo(request)
    factory = request.app.state.session_factory
    with factory() as session:
        task = session.scalar(
            sa_select(WorkTask).where(WorkTask.org_id == ctx.org.id, WorkTask.ref == body.task_ref)
        )
        if task is None:
            raise ApiError(
                422,
                "invalid_input",
                f"Unknown task {body.task_ref}.",
                details={"task_ref": body.task_ref},
            )
        plan = None
        if body.plan_id:
            plan = session.scalar(
                sa_select(PlanResult).where(
                    PlanResult.id == body.plan_id, PlanResult.org_id == ctx.org.id
                )
            )
            if plan is None:
                raise ApiError(404, "not_found", "Plan not found in your organization.")
        observed_at = utcnow()
        if body.observed_at:
            try:
                observed_at = as_utc(
                    dt.datetime.fromisoformat(str(body.observed_at).replace("Z", "+00:00"))
                )
            except ValueError:
                raise ApiError(
                    422, "invalid_input", "observed_at must be an ISO timestamp."
                ) from None
        if body.evidence_type not in EVIDENCE_TYPES:
            raise ApiError(
                422,
                "invalid_input",
                f"evidence_type must be one of {list(EVIDENCE_TYPES)}.",
                details={"evidence_type": body.evidence_type},
            )
        # Aggregate limit: the task's declared area bounds all
        # observations — no double counting (corrections replace via
        # correction_of, they do not add).
        declared = float(task.required_area_ac or 0)
        correction_root = None
        if body.correction_of_id:
            original = session.get(OutcomeObservation, body.correction_of_id)
            if original is None or original.org_id != ctx.org.id:
                raise ApiError(404, "not_found", "The corrected observation does not exist.")
            if original.correction_of_id is not None:
                raise ApiError(
                    422,
                    "invalid_input",
                    "Correct the original observation, not a correction.",
                )
            correction_root = original.id
            # the original's contribution is replaced, not added
        rows = list(
            session.scalars(
                sa_select(OutcomeObservation).where(
                    OutcomeObservation.org_id == ctx.org.id,
                    OutcomeObservation.task_ref == body.task_ref,
                )
            )
        )
        superseded = {r.correction_of_id for r in rows if r.correction_of_id}
        # A correction REPLACES its original: the root's contribution is
        # excluded from the running total before the limit check.
        effective = sum(
            float(r.completed_area_ac)
            for r in rows
            if r.id not in superseded and r.id != correction_root
        )
        if declared is not None and effective + body.completed_area_ac > declared + 0.01:
            raise ApiError(
                422,
                "aggregate_limit_exceeded",
                f"Observations for {body.task_ref} would exceed the task's "
                f"required area ({declared} ac) — double counting is rejected.",
                details={
                    "task_ref": body.task_ref,
                    "declared_area_ac": declared,
                    "already_recorded_ac": round(effective, 2),
                },
            )
        outcome = OutcomeObservation(
            id=f"obs-{uuid.uuid4()}",
            org_id=ctx.org.id,
            plan_id=body.plan_id,
            decision_id=None,
            task_ref=body.task_ref,
            completed_area_ac=body.completed_area_ac,
            hours=body.hours,
            cost_cad=body.cost_cad,
            evidence_type=body.evidence_type,
            evidence_ref=body.evidence_ref,
            observed_at=observed_at,
            correction_of_id=correction_root,
            origin="DERIVED",
            demo=demo,
        )
        session.add(outcome)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="outcome.recorded",
            resource_type="outcome",
            resource_ref=outcome.id,
            payload={
                "task_ref": body.task_ref,
                "completed_area_ac": body.completed_area_ac,
                "evidence_type": body.evidence_type,
                "plan_id": body.plan_id,
            },
            origin="DERIVED",
            demo=demo,
        )
        session.commit()
        return _outcome_row(outcome)


def _list_outcomes(request: Request, ctx: AuthContext, plan_id: str | None) -> dict:
    """The outcome ledger: actual observations beside the modeled plan
    totals (planned vs observed, never blended, never causal)."""
    check_permission(ctx, "farm.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    with factory() as session:
        query = sa_select(OutcomeObservation).where(OutcomeObservation.org_id == ctx.org.id)
        if plan_id:
            query = query.where(OutcomeObservation.plan_id == plan_id)
        rows = list(session.scalars(query.order_by(OutcomeObservation.observed_at)))
        modeled = None
        if plan_id:
            plan = session.scalar(
                sa_select(PlanResult).where(
                    PlanResult.id == plan_id, PlanResult.org_id == ctx.org.id
                )
            )
            if plan is None:
                raise ApiError(404, "not_found", "Plan not found in your organization.")
            result = json.loads(plan.result_json)
            modeled = {
                "note": "modeled plan totals — shown beside observations, never "
                "blended and never proof of causal savings",
                "fulfilled_ac": result["totals"]["fulfilled_ac"],
                "by_task_ac": result["totals"]["by_task_ac"],
            }
        # A correction REPLACES its original observation: count the
        # corrections, skip the superseded originals.
        superseded = {r.correction_of_id for r in rows if r.correction_of_id}
        observed_by_task: dict[str, float] = {}
        for r in rows:
            if r.id in superseded:
                continue
            observed_by_task[r.task_ref] = observed_by_task.get(r.task_ref, 0.0) + float(
                r.completed_area_ac
            )
        return {
            "items": [_outcome_row(r) for r in rows],
            "modeled": modeled,
            "observed_by_task_ac": {k: round(v, 2) for k, v in sorted(observed_by_task.items())},
        }


# ----------------------------------------------------- route wiring -----


@decision_router.post("/plans/{plan_id}/approve")
def approve_plan(
    plan_id: str,
    body: ApproveBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    return _approve_plan(request, ctx, plan_id, body)


@decision_router.get("/decisions")
def list_decisions(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    return _list_decisions(request, ctx)


@decision_router.post("/decisions/{decision_id}/withdraw")
def withdraw_decision(
    decision_id: str,
    body: WithdrawBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    return _withdraw_decision(request, ctx, decision_id, body)


@decision_router.post("/outcomes")
def record_outcome(
    body: OutcomeBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    return _record_outcome(request, ctx, body)


@decision_router.get("/outcomes")
def list_outcomes(
    request: Request,
    plan_id: str | None = None,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    return _list_outcomes(request, ctx, plan_id)
