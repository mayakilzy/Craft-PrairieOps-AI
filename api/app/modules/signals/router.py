"""P03 signals API: weather source state/refresh, readiness confirmation,
versioned operation rules, slot-window assessment (forecast candidates,
user-confirmed windows, hypothetical scenarios) and the transparent
baseline evaluation (CONTRACTS.md §4 'signals' group).

Every query is org-scoped; cross-org reads fail closed (P03-T06).
Provenance is explicit everywhere: mode, source, issued/valid/expires
timestamps, rule id + version, and MANUAL_ASSUMPTION for hypotheticals.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from pydantic import Field as PydField
from sqlalchemy import func, select

from ...auth_deps import AuthContext, check_permission, get_auth_context, verify_csrf
from ...clock import as_utc, utcnow
from ...errors import ApiError
from ...paths import repo_root
from ..farm.events import emit_domain_event
from ..farm.models import CropReadiness, Field
from ..farm.router import _is_demo, _latest_readiness, _parse_utc, _require_farm_org
from . import evaluation
from .adapters import (
    PUBLIC,
    SYNTHETIC,
    SYNTHETIC_SOURCE,
    adapter_for,
    load_baseline_fixture,
)
from .engine import (
    DEFAULT_SLOT_MINUTES,
    FORECAST_CANDIDATE,
    HYPOTHETICAL,
    SIGNAL_FRESH,
    SIGNAL_MANUAL,
    SIGNAL_MISSING,
    SIGNAL_STALE,
    USER_CONFIRMED,
    HardClosure,
    RuleConfig,
    SignalSample,
    evaluate_hypothetical,
    evaluate_window,
    group_slots,
)
from .models import (
    BaselineEvaluation,
    OperationRule,
    SignalSourceState,
    WeatherSignal,
    WorkWindowAssessment,
)

router = APIRouter(prefix="/signals", tags=["signals"])

MAX_INGEST_RECORDS = 1000
READINESS_STATUSES = ("READY", "NOT_READY", "UNKNOWN")
PROVENANCES = (FORECAST_CANDIDATE, USER_CONFIRMED, HYPOTHETICAL)


# ---------------------------------------------------------------- helpers


def _signal_freshness(sig: WeatherSignal, now: dt.datetime) -> str:
    if now >= as_utc(sig.valid_to) or now >= as_utc(sig.expires_at):
        return SIGNAL_STALE
    if now < as_utc(sig.valid_from):
        return SIGNAL_STALE  # not yet valid at read time
    return SIGNAL_FRESH


def _signal_row(sig: WeatherSignal, now: dt.datetime) -> dict:
    return {
        "id": sig.id,
        "variable": sig.variable,
        "value": float(sig.value),
        "unit": sig.unit,
        "forecast": bool(sig.forecast),
        "issued_at": as_utc(sig.issued_at).isoformat(),
        "valid_from": as_utc(sig.valid_from).isoformat(),
        "valid_to": as_utc(sig.valid_to).isoformat(),
        "expires_at": as_utc(sig.expires_at).isoformat(),
        "source": sig.source,
        "quality": sig.quality,
        "coverage": sig.coverage,
        "origin": sig.origin,
        "demo": bool(sig.demo),
        "state": _signal_freshness(sig, now),
    }


def _mode_origin_filter(mode: str):
    """Which signal origins the current mode serves — SYNTHETIC never
    serves under a PUBLIC badge and vice versa (no silent fallback)."""
    if mode == SYNTHETIC:
        return WeatherSignal.origin == SYNTHETIC
    if mode == PUBLIC:
        return WeatherSignal.origin == "PUBLIC"
    return None  # UNAVAILABLE: report the cached latest row, honestly stale


def _latest_signal(session, org_id: str, variable: str, mode: str) -> WeatherSignal | None:
    origin_filter = _mode_origin_filter(mode)
    query = (
        select(WeatherSignal)
        .where(
            WeatherSignal.org_id == org_id,
            WeatherSignal.variable == variable,
        )
        .order_by(WeatherSignal.issued_at.desc())
        .limit(1)
    )
    if origin_filter is not None:
        query = query.where(origin_filter)
    return session.scalar(query)


def _state_row(session, org_id: str) -> SignalSourceState | None:
    return session.scalar(select(SignalSourceState).where(SignalSourceState.org_id == org_id))


def _window_row(row: WorkWindowAssessment, field_ref: str) -> dict:
    return {
        "id": row.id,
        "field_ref": field_ref,
        "rule_id": row.rule_id,
        "rule_version": row.rule_version,
        "slot_start_at": as_utc(row.slot_start_at).isoformat(),
        "slot_end_at": as_utc(row.slot_end_at).isoformat(),
        "result": row.result,
        "reasons": json.loads(row.reasons_json or "[]"),
        "provenance": row.provenance,
        "signal_state": row.signal_state,
        "readiness_status": row.readiness_status,
        "execution_ready": bool(row.execution_ready),
        "state_version": row.state_version,
        "stale": bool(row.stale),
        "stale_reason": row.stale_reason,
        "assumed_inputs": json.loads(row.assumed_inputs_json or "{}"),
        "created_at": as_utc(row.created_at).isoformat(),
    }


def _rule_row(rule: OperationRule) -> dict:
    return {
        "rule_id": rule.rule_id,
        "version": rule.version,
        "operation": rule.operation,
        "crop_codes": json.loads(rule.crop_codes_json or '["*"]'),
        "requires_confirmed_readiness": bool(rule.requires_confirmed_readiness),
        "conditions": json.loads(rule.conditions_json or "{}"),
        "validation_status": rule.validation_status,
        "limitations": rule.limitations,
        "active": bool(rule.active),
        "origin": rule.origin,
    }


def _rule_config(rule: OperationRule) -> RuleConfig:
    conditions = json.loads(rule.conditions_json or "{}")
    max_precip = conditions.get("max_precip_probability")
    return RuleConfig(
        rule_id=rule.rule_id,
        version=rule.version,
        requires_confirmed_readiness=rule.requires_confirmed_readiness,
        max_precip_probability=float(max_precip) if max_precip is not None else None,
        freshness_required=bool(conditions.get("freshness_required", True)),
    )


def _field(session, ctx: AuthContext, field_ref: str) -> Field:
    field = session.scalar(
        select(Field).where(Field.ref == field_ref, Field.owner_org_id == ctx.org.id)
    )
    if field is None:
        raise ApiError(
            404, "not_found", f"Field '{field_ref}' is not visible to your organization."
        )
    return field


def _rule(session, ctx: AuthContext, rule_id: str | None, version: int | None) -> OperationRule:
    query = select(OperationRule).where(
        OperationRule.org_id == ctx.org.id, OperationRule.active.is_(True)
    )
    if rule_id is not None:
        query = query.where(OperationRule.rule_id == rule_id)
    if version is not None:
        query = query.where(OperationRule.version == version)
    rule = session.scalar(query.order_by(OperationRule.version.desc()).limit(1))
    if rule is None:
        raise ApiError(
            404,
            "not_found",
            "No active operation rule is visible to your organization; create one first.",
        )
    return rule


def _mark_field_windows_stale(session, org_id: str, field_id: str, reason: str) -> int:
    """Previous assessments are preserved and marked stale — never silently
    mutated (ENGINES §2.2 step 6, P03-T05)."""
    rows = list(
        session.scalars(
            select(WorkWindowAssessment).where(
                WorkWindowAssessment.org_id == org_id,
                WorkWindowAssessment.field_id == field_id,
                WorkWindowAssessment.stale.is_(False),
            )
        )
    )
    for row in rows:
        row.stale = True
        row.stale_reason = reason
        row.state_version += 1
    return len(rows)


def _sample_from_signal(sig: WeatherSignal | None) -> SignalSample | None:
    if sig is None:
        return None
    return SignalSample(
        precip_probability=float(sig.value),
        unit=sig.unit,
        issued_at=as_utc(sig.issued_at),
        valid_from=as_utc(sig.valid_from),
        valid_to=as_utc(sig.valid_to),
        expires_at=as_utc(sig.expires_at),
        source=sig.source,
        forecast=bool(sig.forecast),
        signal_id=sig.id,
    )


# ---------------------------------------------------------------- status


class RefreshBody(BaseModel):
    pass


@router.get("/status")
def get_status(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    check_permission(ctx, "signals.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    now = utcnow()
    with factory() as session:
        state = _state_row(session, ctx.org.id)
        mode = state.mode if state else settings.signals_mode
        cached = None
        if state is not None and state.cached_signal_id is not None:
            sig = session.get(WeatherSignal, state.cached_signal_id)
            if sig is not None:
                cached = _signal_row(sig, now)
        return {
            "mode": mode,
            "state": state.state if state else "NO_DATA",
            "last_attempt_at": as_utc(state.last_attempt_at).isoformat()
            if state and state.last_attempt_at
            else None,
            "last_success_at": as_utc(state.last_success_at).isoformat()
            if state and state.last_success_at
            else None,
            "last_error": state.last_error if state else None,
            "cached_signal": cached,
            "adapter": adapter_for(mode, settings.public_adapter_enabled).describe(),
            "now": now.isoformat(),
        }


@router.post("/refresh")
def refresh(
    request: Request,
    _: RefreshBody | None = None,
    ctx: AuthContext = Depends(get_auth_context),
    __csrf: None = Depends(verify_csrf),
) -> dict:
    """Authorized adapter refresh in the configured mode. No silent
    fallback: SYNTHETIC produces fixture data, PUBLIC reports its own
    state, UNAVAILABLE stays unavailable (P03-T02/T06)."""
    check_permission(ctx, "signals.manage")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    now = utcnow()
    mode = settings.signals_mode
    adapter = adapter_for(mode, settings.public_adapter_enabled)
    result = adapter.fetch(now=now)
    with factory() as session:
        state = _state_row(session, ctx.org.id)
        if state is None:
            state = SignalSourceState(
                id=f"sigstate-{ctx.org.id}", org_id=ctx.org.id, mode=mode, state=result.state
            )
            session.add(state)
        state.mode = mode
        state.state = result.state
        state.last_attempt_at = now
        state.last_error = result.error
        inserted = 0
        if result.ok:
            state.last_success_at = now
            for sample in result.samples:
                sig = WeatherSignal(
                    id=f"sig-{str(uuid.uuid4())}",
                    org_id=ctx.org.id,
                    variable=sample.variable,
                    value=sample.value,
                    unit=sample.unit,
                    forecast=sample.forecast,
                    issued_at=sample.issued_at,
                    valid_from=sample.valid_from,
                    valid_to=sample.valid_to,
                    expires_at=sample.expires_at,
                    source=sample.source,
                    quality=sample.quality,
                    coverage=sample.coverage,
                    origin=sample.origin,
                    demo=_is_demo(request),
                )
                session.add(sig)
                session.flush()
                state.cached_signal_id = sig.id
                inserted += 1
            emit_domain_event(
                session,
                org_id=ctx.org.id,
                event_type="signal.forecast.updated",
                resource_type="weather_signal",
                resource_ref=SYNTHETIC_SOURCE if mode == SYNTHETIC else mode,
                payload={"mode": mode, "inserted": inserted},
            )
        session.commit()
    return {
        "mode": mode,
        "state": result.state,
        "ok": result.ok,
        "inserted": inserted,
        "error": result.error,
        "now": now.isoformat(),
    }


@router.get("/current")
def get_current(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    check_permission(ctx, "signals.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    now = utcnow()
    mode = settings.signals_mode
    with factory() as session:
        variables = list(
            session.scalars(
                select(WeatherSignal.variable)
                .where(WeatherSignal.org_id == ctx.org.id)
                .distinct()
                .order_by(WeatherSignal.variable)
            )
        )
        items = []
        for variable in variables:
            sig = _latest_signal(session, ctx.org.id, variable, mode)
            if sig is None:
                # In PUBLIC mode a missing variable is honest NO_DATA for
                # that variable — the synthetic rows are never shown.
                items.append(
                    {
                        "variable": variable,
                        "state": SIGNAL_MISSING,
                        "mode": mode,
                        "note": (
                            "no public-origin signal for this variable; synthetic data "
                            "is not substituted (no silent fallback)"
                            if mode == PUBLIC
                            else "no signal recorded yet"
                        ),
                    }
                )
                continue
            items.append(_signal_row(sig, now) | {"mode": mode})
        state = _state_row(session, ctx.org.id)
        return {
            "mode": mode,
            "now": now.isoformat(),
            "retrieval_state": state.state if state else "NO_DATA",
            "last_success_at": as_utc(state.last_success_at).isoformat()
            if state and state.last_success_at
            else None,
            "items": items,
        }


@router.get("/history")
def get_history(
    request: Request,
    limit: int = 20,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    check_permission(ctx, "signals.read")
    _require_farm_org(ctx)
    limit = max(1, min(limit, 100))
    factory = request.app.state.session_factory
    now = utcnow()
    with factory() as session:
        rows = list(
            session.scalars(
                select(WeatherSignal)
                .where(WeatherSignal.org_id == ctx.org.id)
                .order_by(WeatherSignal.issued_at.desc())
                .limit(limit)
            )
        )
        return {"items": [_signal_row(sig, now) for sig in rows]}


# ---------------------------------------------------------------- readiness


class ReadinessBody(BaseModel):
    field_ref: str = PydField(min_length=1, max_length=64)
    status: str
    moisture_pct: float | None = PydField(default=None, ge=0, le=100)
    notes: str | None = PydField(default=None, max_length=2000)


@router.post("/readiness")
def record_readiness(
    body: ReadinessBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Authorized observation / readiness confirmation (CONTRACTS §2:
    human-confirmed, never assumed). Marks prior window assessments for
    the field stale and records the change event for P04 replanning."""
    check_permission(ctx, "signals.manage")
    _require_farm_org(ctx)
    if body.status not in READINESS_STATUSES:
        raise ApiError(
            422,
            "validation",
            "status must be READY, NOT_READY or UNKNOWN.",
            details={"status": body.status},
        )
    factory = request.app.state.session_factory
    now = utcnow()
    with factory() as session:
        field = _field(session, ctx, body.field_ref)
        rec = CropReadiness(
            id=f"read-{str(uuid.uuid4())}",
            field_id=field.id,
            org_id=ctx.org.id,
            status=body.status,
            observed_at=now,
            moisture_pct=body.moisture_pct,
            notes=body.notes,
            confirmed_by_user_id=ctx.user.id,
            source="USER_CONFIRMED",
            origin="DERIVED",
            demo=_is_demo(request),
        )
        session.add(rec)
        session.flush()
        stale_count = _mark_field_windows_stale(session, ctx.org.id, field.id, "readiness_changed")
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="farm.readiness.updated",
            resource_type="crop_readiness",
            resource_ref=body.field_ref,
            resource_version=stale_count + 1,
            payload={
                "status": body.status,
                "observed_at": now.isoformat(),
                "stale_windows": stale_count,
            },
        )
        session.commit()
        return {
            "field_ref": body.field_ref,
            "status": body.status,
            "observed_at": now.isoformat(),
            "moisture_pct": body.moisture_pct,
            "windows_marked_stale": stale_count,
            "confirmed_by": ctx.user.ref,
        }


@router.get("/readiness")
def get_readiness(
    request: Request,
    field_ref: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    check_permission(ctx, "signals.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    with factory() as session:
        field = _field(session, ctx, field_ref)
        item = _latest_readiness(session, field.id)
        return {"field_ref": field_ref, "readiness": item}


# ---------------------------------------------------------------- rules


class RuleBody(BaseModel):
    rule_id: str = PydField(min_length=1, max_length=64)
    version: int = PydField(default=1, ge=1)
    operation: str = PydField(default="HARVEST", max_length=32)
    crop_codes: list[str] = PydField(default_factory=lambda: ["*"])
    requires_confirmed_readiness: bool = True
    conditions: dict = PydField(default_factory=dict)
    validation_status: str = PydField(default="ILLUSTRATIVE_DEMO", max_length=24)
    limitations: str = PydField(default="", max_length=4000)


@router.get("/rules")
def list_rules(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    check_permission(ctx, "signals.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    with factory() as session:
        rules = list(
            session.scalars(
                select(OperationRule)
                .where(OperationRule.org_id == ctx.org.id)
                .order_by(OperationRule.rule_id, OperationRule.version)
            )
        )
        return {"items": [_rule_row(r) for r in rules]}


@router.post("/rules")
def create_rule(
    body: RuleBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Create one versioned rule. Thresholds are the authorized user's
    responsibility: unconfirmed rules stay labeled ILLUSTRATIVE_DEMO and
    are displayed as assumptions, not agronomic guidance."""
    check_permission(ctx, "signals.manage")
    _require_farm_org(ctx)
    if "max_precip_probability" in body.conditions:
        value = body.conditions["max_precip_probability"]
        if not isinstance(value, (int, float)) or not 0.0 <= float(value) <= 1.0:
            raise ApiError(
                422,
                "validation",
                "max_precip_probability must be a fraction in [0, 1].",
                details={"conditions": body.conditions},
            )
    factory = request.app.state.session_factory
    with factory() as session:
        existing = session.scalar(
            select(OperationRule).where(
                OperationRule.org_id == ctx.org.id,
                OperationRule.rule_id == body.rule_id,
                OperationRule.version == body.version,
            )
        )
        if existing is not None:
            raise ApiError(
                409,
                "rule_version_conflict",
                f"Rule {body.rule_id} version {body.version} already exists; "
                "increment the version to change it.",
            )
        rule = OperationRule(
            id=f"rule-{str(uuid.uuid4())}",
            org_id=ctx.org.id,
            rule_id=body.rule_id,
            version=body.version,
            operation=body.operation,
            crop_codes_json=json.dumps(body.crop_codes),
            requires_confirmed_readiness=body.requires_confirmed_readiness,
            conditions_json=json.dumps(body.conditions),
            validation_status=body.validation_status,
            limitations=body.limitations,
            created_by_user_id=ctx.user.id,
            origin="DERIVED",
            demo=_is_demo(request),
        )
        session.add(rule)
        session.commit()
        return _rule_row(rule)


# ---------------------------------------------------------------- windows


class ClosureBody(BaseModel):
    start: str
    end: str
    cause: str = PydField(default="closed", max_length=64)


class EvaluateBody(BaseModel):
    field_ref: str = PydField(min_length=1, max_length=64)
    rule_id: str | None = PydField(default=None, max_length=64)
    rule_version: int | None = PydField(default=None, ge=1)
    hard_closures: list[ClosureBody] = PydField(default_factory=list)
    window_start: str | None = None
    window_end: str | None = None
    slot_minutes: int = PydField(default=DEFAULT_SLOT_MINUTES, ge=15, le=240)


@router.post("/windows/evaluate")
def evaluate_windows(
    body: EvaluateBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Evaluate slots → ELIGIBLE / INELIGIBLE / UNKNOWN with reasons
    (ENGINES §2.2). The result is a FORECAST CANDIDATE, not an approval:
    stale/missing inputs yield UNKNOWN, hard closures win, and confirmed
    readiness is required when the rule demands it."""
    check_permission(ctx, "signals.manage")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    mode = settings.signals_mode
    now = utcnow()
    with factory() as session:
        field = _field(session, ctx, body.field_ref)
        rule = _rule(session, ctx, body.rule_id, body.rule_version)
        readiness = _latest_readiness(session, field.id)
        readiness_status = (readiness or {}).get("status", "UNKNOWN")
        signal = _latest_signal(session, ctx.org.id, "precip_probability", mode)
        sample = _sample_from_signal(signal)

        if body.window_start and body.window_end:
            window_start = _parse_utc(body.window_start, "window_start")
            window_end = _parse_utc(body.window_end, "window_end")
        elif sample is not None:
            window_start = sample.valid_from
            window_end = sample.valid_to
        else:
            # No signal at all: still evaluate one honest UNKNOWN slot
            # rather than refusing (the reason says SIGNAL_MISSING).
            window_start = now.replace(minute=0, second=0, microsecond=0)
            window_end = window_start + dt.timedelta(minutes=body.slot_minutes)
        if window_start >= window_end:
            raise ApiError(422, "validation", "window_start must precede window_end.")

        closures = []
        for c in body.hard_closures:
            c_start = _parse_utc(c.start, "hard_closures.start")
            c_end = _parse_utc(c.end, "hard_closures.end")
            if c_start >= c_end:
                raise ApiError(422, "validation", "each hard closure needs start before end.")
            closures.append(HardClosure(start=c_start, end=c_end, cause=c.cause))

        results = evaluate_window(
            window_start=window_start,
            window_end=window_end,
            slot_minutes=body.slot_minutes,
            now=now,
            readiness_status=readiness_status,
            signal=sample,
            rule=_rule_config(rule),
            hard_closures=closures,
        )
        closures_json = json.dumps(
            [
                {"start": c.start.isoformat(), "end": c.end.isoformat(), "cause": c.cause}
                for c in closures
            ]
        )
        stored = []
        for r in results:
            row = WorkWindowAssessment(
                id=str(uuid.uuid4()),
                org_id=ctx.org.id,
                field_id=field.id,
                rule_id=rule.rule_id,
                rule_version=rule.version,
                slot_start_at=r.slot_start,
                slot_end_at=r.slot_end,
                result=r.result,
                reasons_json=json.dumps(r.reasons),
                provenance=FORECAST_CANDIDATE,
                signal_id=signal.id if signal is not None else None,
                signal_state=r.signal_state,
                readiness_status=r.readiness_status,
                hard_closures_json=closures_json,
                execution_ready=False,
                origin="DERIVED",
                demo=_is_demo(request),
            )
            session.add(row)
            stored.append(row)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="signal.window.assessed",
            resource_type="work_window",
            resource_ref=body.field_ref,
            payload={
                "rule_id": rule.rule_id,
                "rule_version": rule.version,
                "slots": len(results),
                "provenance": FORECAST_CANDIDATE,
            },
        )
        session.commit()
        return {
            "field_ref": body.field_ref,
            "rule": _rule_row(rule),
            "readiness_status": readiness_status,
            "signal": _signal_row(signal, now) if signal is not None else None,
            "mode": mode,
            "now": now.isoformat(),
            "provenance": FORECAST_CANDIDATE,
            "execution_ready": False,
            "slots": group_slots(results),
            "stored_count": len(stored),
        }


class ConfirmBody(BaseModel):
    field_ref: str = PydField(min_length=1, max_length=64)
    start_at: str
    end_at: str
    note: str | None = PydField(default=None, max_length=500)


@router.post("/windows/confirm")
def confirm_window(
    body: ConfirmBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """A user-confirmed window boundary — distinct from forecast
    candidates and never automatic. Execution-ready in the sense that a
    human confirmed the boundary; the planner (P04) still owns actual
    assignment and approval."""
    check_permission(ctx, "signals.manage")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    now = utcnow()
    with factory() as session:
        field = _field(session, ctx, body.field_ref)
        start = _parse_utc(body.start_at, "start_at")
        end = _parse_utc(body.end_at, "end_at")
        if start >= end:
            raise ApiError(422, "validation", "start_at must precede end_at.")
        rule = _rule(session, ctx, None, None)
        signal = _latest_signal(session, ctx.org.id, "precip_probability", settings.signals_mode)
        signal_state = SIGNAL_MISSING if signal is None else _signal_freshness(signal, now)
        row = WorkWindowAssessment(
            id=str(uuid.uuid4()),
            org_id=ctx.org.id,
            field_id=field.id,
            rule_id=rule.rule_id,
            rule_version=rule.version,
            slot_start_at=start,
            slot_end_at=end,
            result="ELIGIBLE",
            reasons_json=json.dumps(
                ["USER_CONFIRMED_WINDOW"] + ([f"NOTE:{body.note}"] if body.note else [])
            ),
            provenance=USER_CONFIRMED,
            signal_id=signal.id if signal is not None else None,
            signal_state=signal_state,
            readiness_status=(  # snapshot at confirmation time
                (_latest_readiness(session, field.id) or {}).get("status", "UNKNOWN")
            ),
            execution_ready=True,
            origin="DERIVED",
            demo=_is_demo(request),
        )
        session.add(row)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="signal.window.confirmed",
            resource_type="work_window",
            resource_ref=body.field_ref,
            resource_version=rule.version,
            payload={"start_at": start.isoformat(), "end_at": end.isoformat()},
        )
        session.commit()
        return _window_row(row, body.field_ref)


class HypotheticalBody(BaseModel):
    field_ref: str = PydField(min_length=1, max_length=64)
    assumed_precip_probability: float = PydField(ge=0.0, le=1.0)
    assumed_readiness: str = PydField(default="READY")
    start_at: str | None = None
    end_at: str | None = None
    slot_minutes: int = PydField(default=DEFAULT_SLOT_MINUTES, ge=15, le=240)


@router.post("/windows/hypothetical")
def hypothetical_window(
    body: HypotheticalBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Manual hypothetical input when signals are missing or stale
    (P03-T03): allowed with transparent MANUAL_ASSUMPTION provenance and
    never execution-ready — the response says so explicitly."""
    check_permission(ctx, "signals.manage")
    _require_farm_org(ctx)
    if body.assumed_readiness not in READINESS_STATUSES:
        raise ApiError(
            422,
            "validation",
            "assumed_readiness must be READY, NOT_READY or UNKNOWN.",
            details={"assumed_readiness": body.assumed_readiness},
        )
    factory = request.app.state.session_factory
    now = utcnow()
    with factory() as session:
        field = _field(session, ctx, body.field_ref)
        rule = _rule(session, ctx, None, None)
        start = (
            _parse_utc(body.start_at, "start_at")
            if body.start_at
            else now.replace(minute=0, second=0, microsecond=0)
        )
        end = (
            _parse_utc(body.end_at, "end_at")
            if body.end_at
            else start + dt.timedelta(minutes=body.slot_minutes)
        )
        if start >= end:
            raise ApiError(422, "validation", "start_at must precede end_at.")
        res = evaluate_hypothetical(
            slot_start=start,
            slot_end=end,
            assumed_precip_probability=body.assumed_precip_probability,
            assumed_readiness=body.assumed_readiness,
            rule=_rule_config(rule),
        )
        row = WorkWindowAssessment(
            id=str(uuid.uuid4()),
            org_id=ctx.org.id,
            field_id=field.id,
            rule_id=rule.rule_id,
            rule_version=rule.version,
            slot_start_at=res.slot_start,
            slot_end_at=res.slot_end,
            result=res.result,
            reasons_json=json.dumps(res.reasons),
            provenance=HYPOTHETICAL,
            signal_id=None,
            signal_state=SIGNAL_MANUAL,
            readiness_status=body.assumed_readiness,
            assumed_inputs_json=json.dumps(
                {
                    "assumed_precip_probability": body.assumed_precip_probability,
                    "assumed_readiness": body.assumed_readiness,
                }
            ),
            execution_ready=False,
            origin="DERIVED",
            demo=_is_demo(request),
        )
        session.add(row)
        session.commit()
        out = _window_row(row, body.field_ref)
        out["execution_ready"] = False
        out["note"] = (
            "Hypothetical scenario with manual assumptions: decision support only, "
            "not execution-ready."
        )
        return out


@router.get("/windows")
def list_windows(
    request: Request,
    field_ref: str | None = None,
    include_stale: bool = True,
    limit: int = 50,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    """All assessments for the org (optionally one field), with stale
    markers, versions and provenance — prior results stay traceable
    (P03-T05)."""
    check_permission(ctx, "signals.read")
    _require_farm_org(ctx)
    limit = max(1, min(limit, 200))
    factory = request.app.state.session_factory
    with factory() as session:
        query = select(WorkWindowAssessment).where(WorkWindowAssessment.org_id == ctx.org.id)
        if field_ref is not None:
            field = _field(session, ctx, field_ref)
            query = query.where(WorkWindowAssessment.field_id == field.id)
        if not include_stale:
            query = query.where(WorkWindowAssessment.stale.is_(False))
        rows = list(
            session.scalars(query.order_by(WorkWindowAssessment.created_at.desc()).limit(limit))
        )
        field_refs = {
            f.id: f.ref
            for f in session.scalars(select(Field).where(Field.owner_org_id == ctx.org.id))
        }
        return {"items": [_window_row(r, field_refs.get(r.field_id, "?")) for r in rows]}


# ---------------------------------------------------------- public ingest


class IngestRecord(BaseModel):
    variable: str = PydField(min_length=1, max_length=32)
    value: float = PydField(allow_inf_nan=False)
    unit: str = PydField(min_length=1, max_length=16)
    forecast: bool = True
    issued_at: str
    valid_from: str
    valid_to: str
    expires_at: str | None = None
    coverage: str = PydField(default="public region", max_length=200)


class PublicIngestBody(BaseModel):
    """Validated manual public ingest with provenance (DATA_GOVERNANCE
    §1: the practical authorized public-data path in the offline demo —
    e.g. a manually downloaded ECCC CSV)."""

    source_name: str = PydField(min_length=1, max_length=64)
    license: str = PydField(min_length=1, max_length=200)
    records: list[IngestRecord] = PydField(min_length=1)


@router.post("/public/ingest")
def public_ingest(
    body: PublicIngestBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    check_permission(ctx, "signals.manage")
    _require_farm_org(ctx)
    if len(body.records) > MAX_INGEST_RECORDS:
        raise ApiError(
            413,
            "unbounded_input",
            f"Public ingest exceeds {MAX_INGEST_RECORDS} records.",
        )
    factory = request.app.state.session_factory
    now = utcnow()
    provenance = f"{body.source_name} ({body.license})"
    with factory() as session:
        inserted = []
        for rec in body.records:
            issued = _parse_utc(rec.issued_at, "issued_at")
            valid_from = _parse_utc(rec.valid_from, "valid_from")
            valid_to = _parse_utc(rec.valid_to, "valid_to")
            expires = _parse_utc(rec.expires_at, "expires_at") if rec.expires_at else valid_to
            if valid_from >= valid_to or issued > valid_from:
                raise ApiError(
                    422,
                    "validation",
                    f"Record '{rec.variable}': issued_at must precede valid_from, "
                    "which must precede valid_to.",
                )
            row = WeatherSignal(
                id=str(uuid.uuid4()),
                org_id=ctx.org.id,
                variable=rec.variable,
                value=rec.value,
                unit=rec.unit,
                forecast=rec.forecast,
                issued_at=issued,
                valid_from=valid_from,
                valid_to=valid_to,
                expires_at=expires,
                source=provenance,
                quality="OK",
                coverage=rec.coverage,
                origin="PUBLIC",
                demo=_is_demo(request),
            )
            session.add(row)
            inserted.append(row)
        emit_domain_event(
            session,
            org_id=ctx.org.id,
            event_type="signal.forecast.updated",
            resource_type="weather_signal",
            resource_ref=body.source_name,
            payload={"ingested": len(inserted), "license": body.license},
        )
        session.commit()
        return {
            "source": provenance,
            "inserted": len(inserted),
            "items": [_signal_row(r, now) for r in inserted],
        }


# ------------------------------------------------------------- evaluation


class EvaluationRunBody(BaseModel):
    source: str = PydField(default="fixture", pattern="^(fixture|records)$")
    records: list[dict] | None = None
    train_count: int | None = PydField(default=None, ge=1)
    test_count: int | None = PydField(default=None, ge=1)


@router.post("/evaluation/run")
def run_evaluation(
    body: EvaluationRunBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    """Run the transparent baseline evaluation (P03-T04). The fixture run
    computes every number from signals_case.json — nothing is hardcoded —
    and persists the result with version, data lineage and limitations.
    Too few labels → INSUFFICIENT_DATA, never a fabricated score."""
    check_permission(ctx, "signals.read")
    _require_farm_org(ctx)
    factory = request.app.state.session_factory
    fixture_meta: dict = {}
    if body.source == "fixture":
        records, fixture_meta = load_baseline_fixture()
        source_label = "master-plan/fixtures/signals_case.json"
        train_count = fixture_meta.get("train_first_n")
        test_count = fixture_meta.get("test_last_n")
        fixture_sha = hashlib.sha256(
            (repo_root() / "master-plan" / "fixtures" / "signals_case.json").read_bytes()
        ).hexdigest()
    else:
        if not body.records:
            raise ApiError(422, "validation", "source 'records' requires a non-empty records list.")
        records = body.records
        source_label = "inline records"
        train_count = body.train_count
        test_count = body.test_count
        fixture_sha = None
    result = evaluation.run_baseline(
        records,
        train_count=train_count,
        test_count=test_count,
        source_label=source_label,
    )
    lineage = {
        "source": source_label,
        "fixture_sha256": fixture_sha,
        "total_records": result["total_records"],
        "valid_records": result["valid_records"],
        "rejected": result["rejected_records"],
        "fixture_origin": fixture_meta.get("origin"),
        "disclaimer": fixture_meta.get("disclaimer"),
    }
    with factory() as session:
        version = (
            session.scalar(
                select(func.max(BaselineEvaluation.version)).where(
                    BaselineEvaluation.org_id == ctx.org.id
                )
            )
            or 0
        ) + 1
        row = BaselineEvaluation(
            id=str(uuid.uuid4()),
            org_id=ctx.org.id,
            version=version,
            method=result["method"],
            status=result["status"],
            train_count=result["train_count"],
            test_count=result["test_count"],
            train_rate=result["train_rate"],
            brier=result["brier"],
            coverage_pct=result["coverage_pct"],
            lineage_json=json.dumps(lineage),
            split_json=json.dumps(result["split"]),
            limitations=result["limitations"],
            created_by_user_id=ctx.user.id,
            origin="SYNTHETIC" if body.source == "fixture" else "DERIVED",
            demo=_is_demo(request),
        )
        session.add(row)
        session.commit()
        out = dict(result)
        out["evaluation_id"] = row.id
        out["version"] = version
        out["lineage"] = lineage
        return out


@router.get("/evaluation/runs")
def list_evaluations(
    request: Request,
    limit: int = 20,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    check_permission(ctx, "signals.read")
    _require_farm_org(ctx)
    limit = max(1, min(limit, 100))
    factory = request.app.state.session_factory
    with factory() as session:
        rows = list(
            session.scalars(
                select(BaselineEvaluation)
                .where(BaselineEvaluation.org_id == ctx.org.id)
                .order_by(BaselineEvaluation.version.desc())
                .limit(limit)
            )
        )
        return {
            "items": [
                {
                    "id": r.id,
                    "version": r.version,
                    "method": r.method,
                    "status": r.status,
                    "train_count": r.train_count,
                    "test_count": r.test_count,
                    "train_rate": float(r.train_rate) if r.train_rate is not None else None,
                    "brier": float(r.brier) if r.brier is not None else None,
                    "coverage_pct": float(r.coverage_pct) if r.coverage_pct is not None else None,
                    "lineage": json.loads(r.lineage_json or "{}"),
                    "limitations": r.limitations,
                    "created_at": as_utc(r.created_at).isoformat(),
                }
                for r in rows
            ]
        }
