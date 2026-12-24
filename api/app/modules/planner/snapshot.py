"""Immutable planning snapshots (ENGINES §3.1, P04-B2).

Two entry points:

- ``normalize_case``: an explicit scenario record (the reference fixture
  shape: horizon, slot_count, tasks/machines/operators with SLOT INDICES)
  validated and normalized into the canonical snapshot JSON. Used for the
  fixture, negative cases and randomized instances.
- ``build_farm_snapshot``: captures the live P02 farm data (tasks,
  machines, operators, availability, storage) and the P03 signals
  contract — ONLY effectively execution-eligible confirmed windows grant
  scheduling permissions (``effective_window_eligibility``, never the
  stored ``execution_ready`` boolean alone). Elapsed time is never
  scheduled as future work.

Snapshots are plain JSON-serializable dicts; the persistence layer stores
them verbatim and never mutates them. Validation fails closed: missing
critical operational information is recorded as an UNKNOWN constraint
(it blocks execution-readiness, never capacity) and invalid numbers,
units or references are rejected as INVALID_INPUT.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from typing import Any

from sqlalchemy import select as sa_select

from ...clock import as_utc, utcnow

SNAPSHOT_SCHEMA_VERSION = 1
MAX_SLOT_COUNT = 96  # 4 days of hourly slots — documented horizon ceiling
MAX_HORIZON_HOURS = 48
READINESS_VALUES = ("READY", "NOT_READY", "UNKNOWN")

# Critical inputs that block an execution-ready claim while unmodeled.
UNKNOWN_CONSTRAINTS = {
    "travel_setup": "TRAVEL_SETUP_UNMODELED",
    "storage": "STORAGE_UNMODELED",
    "haul": "HAUL_UNMODELED",
    "yield": "YIELD_UNMODELED",
}


class SnapshotInvalid(Exception):
    """Structured validation error → INVALID_INPUT (ENGINES §10)."""

    def __init__(self, reason: str, details: dict | None = None):
        super().__init__(reason)
        self.reason = reason
        self.details = details or {}


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SnapshotInvalid(f"{name} must be a number", {"field": name})
    value = float(value)
    if not math.isfinite(value):
        raise SnapshotInvalid(f"{name} must be finite", {"field": name})
    return value


def _positive(value: Any, name: str) -> float:
    v = _finite(value, name)
    if v <= 0:
        raise SnapshotInvalid(f"{name} must be positive", {"field": name, "value": v})
    return v


def _slots(value: Any, slot_count: int, name: str) -> list[int]:
    """Slot indices for eligibility/availability. An EMPTY list is valid —
    a task with no eligible window or a resource with no availability is
    an honest scenario (reported as unmet work, never an input error)."""
    if not isinstance(value, list):
        raise SnapshotInvalid(f"{name} must be a list of slot indices", {"field": name})
    out = []
    for s in value:
        if isinstance(s, bool) or not isinstance(s, int):
            raise SnapshotInvalid(f"{name} entries must be integers", {"field": name})
        if not 0 <= s < slot_count:
            raise SnapshotInvalid(
                f"{name} slot index {s} outside the horizon (0..{slot_count - 1})",
                {"field": name, "slot": s, "slot_count": slot_count},
            )
        out.append(s)
    return sorted(set(out))


def _capabilities(value: Any, name: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise SnapshotInvalid(f"{name} must be a non-empty list", {"field": name})
    for c in value:
        if not isinstance(c, str) or not c.strip():
            raise SnapshotInvalid(f"{name} entries must be non-empty strings", {"field": name})
    return sorted({c.strip().upper() for c in value})


def slot_bounds(snapshot: dict) -> list[dict]:
    """Deterministic slot index → UTC interval table for the horizon."""
    raw = snapshot["horizon_start"]
    start = (
        as_utc(raw)
        if isinstance(raw, dt.datetime)
        else as_utc(dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00")))
    )
    minutes = snapshot["slot_minutes"]
    return [
        {
            "slot": i,
            "start": start + dt.timedelta(minutes=minutes * i),
            "end": start + dt.timedelta(minutes=minutes * (i + 1)),
        }
        for i in range(snapshot["slot_count"])
    ]


def normalize_case(
    case: dict,
    *,
    org_id: str | None = None,
    case_source: str = "CASE",
) -> dict:
    """Validate and normalize an explicit scenario record (fixture shape)
    into the canonical immutable snapshot JSON."""
    try:
        horizon_start = as_utc(
            dt.datetime.fromisoformat(str(case["horizon_start"]).replace("Z", "+00:00"))
        )
    except (KeyError, ValueError) as exc:
        raise SnapshotInvalid("horizon_start must be an ISO UTC timestamp") from exc
    slot_minutes = int(_positive(case.get("slot_minutes", 60), "slot_minutes"))
    if not 15 <= slot_minutes <= 240:
        raise SnapshotInvalid(
            "slot_minutes must be between 15 and 240", {"slot_minutes": slot_minutes}
        )
    slot_count = int(case.get("slot_count", 0))
    if not 1 <= slot_count <= MAX_SLOT_COUNT:
        raise SnapshotInvalid(f"slot_count must be 1..{MAX_SLOT_COUNT}", {"slot_count": slot_count})
    horizon_end = horizon_start + dt.timedelta(minutes=slot_minutes * slot_count)

    tasks_raw = case.get("tasks") or []
    machines_raw = case.get("machines") or []
    operators_raw = case.get("operators") or []
    if not tasks_raw:
        raise SnapshotInvalid("at least one task is required")

    task_ids: set[str] = set()
    tasks = []
    for t in tasks_raw:
        tid = str(t.get("id", "")).strip()
        if not tid:
            raise SnapshotInvalid("each task needs an id")
        if tid in task_ids:
            raise SnapshotInvalid(f"duplicate task id {tid}")
        task_ids.add(tid)
        readiness = str(t.get("readiness", "READY")).strip().upper()
        if readiness not in READINESS_VALUES:
            # The fixture carries "CONFIRMED_DEMO_ONLY": an explicitly
            # labeled confirmed demo readiness maps to READY with the
            # label preserved in the assumptions.
            if readiness == "CONFIRMED_DEMO_ONLY":
                readiness = "READY"
            else:
                raise SnapshotInvalid(
                    f"task {tid} readiness must be one of {READINESS_VALUES}",
                    {"task": tid, "readiness": readiness},
                )
        priority = int(_finite(t.get("priority", 1), f"task {tid} priority"))
        if priority < 1:
            raise SnapshotInvalid(f"task {tid} priority must be >= 1", {"task": tid})
        tasks.append(
            {
                "id": tid,
                "field_ref": str(t.get("field_ref", tid)),
                "remaining_area_ac": round(
                    _positive(t.get("remaining_area_ac"), f"task {tid} remaining_area_ac"), 2
                ),
                "priority": priority,
                "required_capability": str(t.get("required_capability", "HARVEST")).strip().upper(),
                "eligible_slots": _slots(
                    t.get("eligible_slots"), slot_count, f"task {tid} eligible_slots"
                ),
                "readiness": readiness,
                "source": {"kind": "case", "readiness_label": str(t.get("readiness", "READY"))},
            }
        )

    machine_ids: set[str] = set()
    machines = []
    for m in machines_raw:
        mid = str(m.get("id", "")).strip()
        if not mid:
            raise SnapshotInvalid("each machine needs an id")
        if mid in machine_ids:
            raise SnapshotInvalid(f"duplicate machine id {mid}")
        machine_ids.add(mid)
        machines.append(
            {
                "id": mid,
                "capabilities": _capabilities(m.get("capabilities"), f"machine {mid} capabilities"),
                "rate_ac_per_h": round(
                    _positive(m.get("rate_ac_per_h"), f"machine {mid} rate_ac_per_h"), 2
                ),
                "available_slots": _slots(
                    m.get("available_slots"), slot_count, f"machine {mid} available_slots"
                ),
                "source": {"kind": "case"},
            }
        )

    operator_ids: set[str] = set()
    operators = []
    for o in operators_raw:
        oid = str(o.get("id", "")).strip()
        if not oid:
            raise SnapshotInvalid("each operator needs an id")
        if oid in operator_ids:
            raise SnapshotInvalid(f"duplicate operator id {oid}")
        operator_ids.add(oid)
        max_hours = _positive(o.get("max_scheduled_hours"), f"operator {oid} max_scheduled_hours")
        operators.append(
            {
                "id": oid,
                "capabilities": _capabilities(
                    o.get("capabilities"), f"operator {oid} capabilities"
                ),
                "available_slots": _slots(
                    o.get("available_slots"), slot_count, f"operator {oid} available_slots"
                ),
                "max_scheduled_hours": round(max_hours, 2),
                "source": {"kind": "case"},
            }
        )

    disruptions = _disruptions(case.get("disruptions") or [], slot_count, machine_ids, operator_ids)
    # Constraint inputs: an explicit "constraints" block wins; otherwise a
    # declared assumption (e.g. the fixture's travel_setup_hours: 0) is
    # honored as an explicit value, NOT silently treated as unrestricted.
    constraints = dict(case.get("constraints") or {})
    if (
        "travel_setup_minutes" not in constraints
        and case.get("assumptions", {}).get("travel_setup_hours") is not None
    ):
        constraints["travel_setup_minutes"] = float(case["assumptions"]["travel_setup_hours"]) * 60
    unknowns, assumptions = _constraint_inputs(
        constraints,
        slot_minutes=slot_minutes,
        assumptions=dict(case.get("assumptions") or {}),
    )

    return {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "org_id": org_id,
        "case_id": case.get("case_id"),
        "source": case_source,
        "horizon_start": horizon_start.isoformat(),
        "horizon_end": horizon_end.isoformat(),
        "slot_minutes": slot_minutes,
        "slot_count": slot_count,
        "operation": str(case.get("operation", "HARVEST")).strip().upper(),
        "tasks": tasks,
        "machines": machines,
        "operators": operators,
        "disruptions": disruptions,
        # Optional supplied soft-cost inputs (objective tier 2); None =
        # not supplied, the objective then reduces to weighted acreage.
        "costs": {
            "machine_hourly_cost": (
                _positive(case.get("costs", {}).get("machine_hourly_cost"), "machine_hourly_cost")
                if (case.get("costs") or {}).get("machine_hourly_cost") is not None
                else None
            ),
            "operator_hourly_cost": (
                _positive(case.get("costs", {}).get("operator_hourly_cost"), "operator_hourly_cost")
                if (case.get("costs") or {}).get("operator_hourly_cost") is not None
                else None
            ),
        },
        "travel_setup_minutes": assumptions.pop("_travel_minutes"),
        "storage_capacity_tonnes": assumptions.pop("_storage_t"),
        "haul_capacity_tonnes_per_slot": assumptions.pop("_haul_t"),
        "yield_t_per_ac": assumptions.pop("_yield_t"),
        "unknowns": unknowns,
        "assumptions": assumptions,
        "provenance": {
            "origin": str(case.get("origin", "SYNTHETIC")),
            "demo": bool(case.get("demo", True)),
            "source_versions": {},  # case snapshots carry no mutable refs
            "window_refs": {},
        },
    }


def _disruptions(raw: list, slot_count: int, machine_ids: set, operator_ids: set) -> list[dict]:
    out = []
    for d in raw:
        rtype = str(d.get("resource_type", "MACHINE")).strip().upper()
        if rtype not in ("MACHINE", "OPERATOR"):
            raise SnapshotInvalid("disruption resource_type must be MACHINE or OPERATOR")
        ref = str(d.get("ref", "")).strip()
        pool = machine_ids if rtype == "MACHINE" else operator_ids
        if ref not in pool:
            raise SnapshotInvalid(f"disruption references unknown {rtype.lower()} {ref}")
        out.append(
            {
                "resource_type": rtype,
                "ref": ref,
                "slots": _slots(d.get("slots"), slot_count, "disruption slots"),
                "cause": str(d.get("cause", "disruption"))[:200],
            }
        )
    return out


def _constraint_inputs(
    constraints: dict,
    *,
    slot_minutes: int,
    assumptions: dict | None = None,
) -> tuple[list[str], dict]:
    """Conservative treatment of travel/storage/haul/yield: explicitly
    supplied → modeled; absent → UNKNOWN constraint that blocks
    execution-readiness (never silently treated as unlimited)."""
    constraints = constraints or {}
    assumptions = dict(assumptions or {})
    unknowns: list[str] = []

    travel = constraints.get("travel_setup_minutes")
    travel_minutes: float | None
    if travel is None:
        travel_minutes = None
        unknowns.append(UNKNOWN_CONSTRAINTS["travel_setup"])
    else:
        travel_minutes = _finite(travel, "travel_setup_minutes")
        if travel_minutes < 0:
            raise SnapshotInvalid("travel_setup_minutes must be >= 0")
        if travel_minutes >= slot_minutes:
            raise SnapshotInvalid(
                "travel_setup_minutes must leave positive productive time in a slot",
                {"travel_setup_minutes": travel_minutes, "slot_minutes": slot_minutes},
            )
    assumptions["travel_setup_minutes"] = travel_minutes

    yield_t = constraints.get("yield_t_per_ac")
    yield_value: float | None
    if yield_t is None:
        yield_value = None
        unknowns.append(UNKNOWN_CONSTRAINTS["yield"])
    else:
        yield_value = _positive(yield_t, "yield_t_per_ac")
    assumptions["yield_t_per_ac"] = yield_value

    storage_t = constraints.get("storage_capacity_tonnes")
    storage_value: float | None
    if storage_t is None:
        storage_value = None
        unknowns.append(UNKNOWN_CONSTRAINTS["storage"])
    else:
        storage_value = _positive(storage_t, "storage_capacity_tonnes")
    assumptions["storage_capacity_tonnes"] = storage_value

    haul_t = constraints.get("haul_capacity_tonnes_per_slot")
    haul_value: float | None
    if haul_t is None or yield_value is None:
        # Haul/storage cannot be evaluated honestly without a yield
        # conversion (no hidden estimate): unmodeled, blocks readiness.
        haul_value = None
        unknowns.append(UNKNOWN_CONSTRAINTS["haul"])
    else:
        haul_value = _positive(haul_t, "haul_capacity_tonnes_per_slot")
    assumptions["haul_capacity_tonnes_per_slot"] = haul_value
    if yield_value is None and storage_value is not None:
        storage_value = None
        unknowns.append(UNKNOWN_CONSTRAINTS["storage"])
        assumptions["storage_capacity_tonnes"] = None

    assumptions["_travel_minutes"] = travel_minutes
    assumptions["_storage_t"] = storage_value
    assumptions["_haul_t"] = haul_value
    assumptions["_yield_t"] = yield_value
    return unknowns, assumptions


# ------------------------------------------------- farm/signals capture ---


def _covered_slots(
    intervals: list[tuple[dt.datetime, dt.datetime, str]], slots: list[dict]
) -> tuple[list[int], list[dict]]:
    """Split an interval list into AVAILABLE slot coverage and explicit
    UNAVAILABLE (disruption) coverage. Conservative: a slot counts as
    available only when FULLY covered by an AVAILABLE interval; any
    overlap with an UNAVAILABLE interval removes it and records a
    disruption entry."""
    available: set[int] = set()
    unavailable: dict[int, str] = {}
    for start, end, status_cause in intervals:
        for s in slots:
            if s["end"] <= start or s["start"] >= end:
                continue
            if status_cause[0] == "AVAILABLE":
                if start <= s["start"] and s["end"] <= end:
                    available.add(s["slot"])
            else:
                unavailable[s["slot"]] = status_cause[1]
    return sorted(available - set(unavailable)), [
        {"slot": slot, "cause": cause} for slot, cause in sorted(unavailable.items())
    ]


def _parse_horizon_start(value: Any, name: str) -> dt.datetime:
    try:
        return as_utc(dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except (TypeError, ValueError) as exc:
        raise SnapshotInvalid(f"{name} must be an ISO UTC timestamp", {"field": name}) from exc


def build_farm_snapshot(
    session,
    *,
    org_id: str,
    signals_mode: str,
    horizon_start: Any = None,
    horizon_hours: int = 4,
    slot_minutes: int = 60,
    operation: str | None = None,
    travel_setup_minutes: Any = None,
    yield_t_per_ac: Any = None,
    now: dt.datetime | None = None,
) -> dict:
    """Capture the live P02 farm data + P03 window contract into one
    immutable snapshot (execution-oriented: only effectively
    execution-eligible confirmed windows grant scheduling permissions).

    Fail-closed defaults: a machine/operator with no explicit AVAILABLE
    availability interval is NOT schedulable; storage/haul/yield/travel are
    unmodeled (they block execution-readiness, never capacity) unless
    supplied or represented in the data. Elapsed time is never scheduled:
    the horizon must start in the future and expired windows are already
    excluded by the effective eligibility check.
    """
    from ..farm.models import (
        Field,
        Machine,
        OperatorResource,
        ResourceAvailability,
        StorageTransport,
        WorkTask,
    )
    from ..signals.eligibility import effective_window_eligibility
    from ..signals.models import WeatherSignal, WorkWindowAssessment

    now = as_utc(now) if now is not None else utcnow()
    horizon_hours = int(_positive(horizon_hours, "horizon_hours"))
    if not 1 <= horizon_hours <= MAX_HORIZON_HOURS:
        raise SnapshotInvalid(f"horizon_hours must be 1..{MAX_HORIZON_HOURS}")
    slot_minutes = int(_positive(slot_minutes, "slot_minutes"))
    if not 15 <= slot_minutes <= 240:
        raise SnapshotInvalid("slot_minutes must be between 15 and 240")

    start = _parse_horizon_start(horizon_start, "horizon_start") if horizon_start else None
    if start is None:
        # Data-driven default: the earliest future AVAILABLE interval of
        # the org's active resources — the operational day being planned.
        earliest = session.scalar(
            sa_select(ResourceAvailability.start_at)
            .where(
                ResourceAvailability.org_id == org_id,
                ResourceAvailability.status == "AVAILABLE",
                ResourceAvailability.start_at > now,
            )
            .order_by(ResourceAvailability.start_at)
        )
        start = as_utc(earliest) if earliest is not None else now
    start = start.replace(
        minute=(start.minute // slot_minutes) * slot_minutes, second=0, microsecond=0
    )
    if start < now:
        raise SnapshotInvalid(
            "horizon_start must be in the future — elapsed time is never scheduled as work",
            {"horizon_start": start.isoformat(), "now": now.isoformat()},
        )
    slot_count = (horizon_hours * 60) // slot_minutes
    if slot_count < 1 or slot_count > MAX_SLOT_COUNT:
        raise SnapshotInvalid(
            f"horizon_hours × slot_minutes yields {slot_count} slots; keep 1..{MAX_SLOT_COUNT}"
        )
    slots = slot_bounds(
        {
            "horizon_start": start.isoformat(),
            "slot_minutes": slot_minutes,
            "slot_count": slot_count,
        }
    )
    horizon_end = start + dt.timedelta(minutes=slot_minutes * slot_count)

    def _resource_rows(model, resource_type: str):
        rows = list(
            session.scalars(
                sa_select(model).where(model.org_id == org_id, model.status == "ACTIVE")
            )
        )
        out = []
        for row in rows:
            intervals = [
                (as_utc(a.start_at), as_utc(a.end_at), (a.status, a.cause or "unavailable"))
                for a in session.scalars(
                    sa_select(ResourceAvailability).where(
                        ResourceAvailability.org_id == org_id,
                        ResourceAvailability.resource_type == resource_type,
                        ResourceAvailability.resource_ref == row.ref,
                    )
                )
            ]
            available, disruptions = _covered_slots(intervals, slots)
            out.append((row, available, disruptions))
        return out

    machines = []
    machine_disruptions = []
    source_versions: dict[str, int] = {}
    for row, available, disruptions in _resource_rows(Machine, "MACHINE"):
        machines.append(
            {
                "id": row.ref,
                "capabilities": sorted(set(json.loads(row.capabilities_json))),
                "rate_ac_per_h": round(float(row.rate_ac_per_h), 2),
                "available_slots": available,
                "source": {"kind": "farm", "state_version": row.state_version},
            }
        )
        source_versions[f"machine:{row.ref}"] = row.state_version
        machine_disruptions.extend(
            {"resource_type": "MACHINE", "ref": row.ref, **d} for d in disruptions
        )

    operators = []
    for row, available, disruptions in _resource_rows(OperatorResource, "OPERATOR"):
        operators.append(
            {
                "id": row.ref,
                "capabilities": sorted(set(json.loads(row.capabilities_json))),
                "available_slots": available,
                "max_scheduled_hours": round(float(row.max_scheduled_hours), 2),
                "source": {"kind": "farm", "state_version": row.state_version},
            }
        )
        source_versions[f"operator:{row.ref}"] = row.state_version
        machine_disruptions.extend(
            {"resource_type": "OPERATOR", "ref": row.ref, **d} for d in disruptions
        )

    # P03 window contract: only effectively execution-eligible confirmed
    # windows (mode-compatible signal origin, complete provenance, not
    # stale, not expired) become scheduling permissions.
    window_rows = list(
        session.scalars(
            sa_select(WorkWindowAssessment)
            .where(
                WorkWindowAssessment.org_id == org_id,
                WorkWindowAssessment.provenance == "USER_CONFIRMED",
                WorkWindowAssessment.result == "ELIGIBLE",
            )
            .order_by(WorkWindowAssessment.slot_start_at)
        )
    )
    signal_ids = {w.signal_id for w in window_rows if w.signal_id}
    signal_origins = (
        {
            s.id: s.origin
            for s in session.scalars(
                sa_select(WeatherSignal).where(WeatherSignal.id.in_(signal_ids))
            )
        }
        if signal_ids
        else {}
    )
    window_refs: dict[str, int] = {}
    effective_windows: dict[str, list[tuple[dt.datetime, dt.datetime]]] = {}
    for w in window_rows:
        effective = effective_window_eligibility(
            w, now=now, mode=signals_mode, signal_origin=signal_origins.get(w.signal_id)
        )
        if effective["execution_ready"]:
            window_refs[w.id] = w.state_version
            effective_windows.setdefault(w.field_id, []).append(
                (as_utc(w.slot_start_at), as_utc(w.slot_end_at))
            )

    tasks = []
    task_rows = list(
        session.scalars(
            sa_select(WorkTask)
            .where(
                WorkTask.org_id == org_id, WorkTask.remaining_area_ac > 0, WorkTask.status != "DONE"
            )
            .order_by(WorkTask.ref)
        )
    )
    if operation is not None:
        task_rows = [t for t in task_rows if t.operation == operation.upper()]
    fields = {
        f.id: f for f in session.scalars(sa_select(Field).where(Field.owner_org_id == org_id))
    }
    for t in task_rows:
        field = fields.get(t.field_id)
        if field is None:
            continue
        task_windows = effective_windows.get(t.field_id, [])
        eligible: set[int] = set()
        for s in slots:
            inside_window = any(ws <= s["start"] and s["end"] <= we for ws, we in task_windows)
            inside_task_bounds = (
                t.window_start_at is None or as_utc(t.window_start_at) <= s["start"]
            ) and (t.window_end_at is None or s["end"] <= as_utc(t.window_end_at))
            if inside_window and inside_task_bounds:
                eligible.add(s["slot"])
        tasks.append(
            {
                "id": t.ref,
                "field_ref": field.ref,
                "remaining_area_ac": round(float(t.remaining_area_ac), 2),
                "priority": int(t.priority) if t.priority and int(t.priority) >= 1 else 1,
                "required_capability": t.required_capability,
                "eligible_slots": sorted(eligible),
                "readiness": t.readiness if t.readiness in READINESS_VALUES else "UNKNOWN",
                "source": {"kind": "farm", "state_version": t.state_version, "status": t.status},
            }
        )
        source_versions[f"task:{t.ref}"] = t.state_version

    # Storage/haul: modeled only when the org actually recorded capacity
    # AND a yield conversion exists (no hidden estimates — without yield
    # the storage constraint cannot be evaluated honestly).
    storage_rows = list(
        session.scalars(
            sa_select(StorageTransport).where(
                StorageTransport.org_id == org_id, StorageTransport.status == "ACTIVE"
            )
        )
    )
    constraints_supplied: dict[str, Any] = {
        "travel_setup_minutes": travel_setup_minutes,
        "yield_t_per_ac": yield_t_per_ac,
    }
    if storage_rows:
        constraints_supplied["storage_capacity_tonnes"] = (
            sum(float(r.capacity_tonnes) for r in storage_rows if r.kind == "STORAGE") or None
        )
        constraints_supplied["haul_capacity_tonnes_per_slot"] = (
            sum(float(r.capacity_tonnes) for r in storage_rows if r.kind == "TRANSPORT") or None
        )
    if storage_rows and yield_t_per_ac is None:
        # capacity exists but no yield → storage stays unmodeled
        constraints_supplied["storage_capacity_tonnes"] = None
        constraints_supplied["haul_capacity_tonnes_per_slot"] = None
    unknowns, assumptions = _constraint_inputs(
        {k: v for k, v in constraints_supplied.items() if v is not None},
        slot_minutes=slot_minutes,
        assumptions={"source": "farm data capture"},
    )

    snapshot = {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "org_id": org_id,
        "case_id": None,
        "source": "FARM_DATA",
        "horizon_start": start.isoformat(),
        "horizon_end": horizon_end.isoformat(),
        "slot_minutes": slot_minutes,
        "slot_count": slot_count,
        "operation": (operation or "HARVEST").upper(),
        "tasks": tasks,
        "machines": machines,
        "operators": operators,
        "disruptions": machine_disruptions,
        "travel_setup_minutes": assumptions.pop("_travel_minutes"),
        "storage_capacity_tonnes": assumptions.pop("_storage_t"),
        "haul_capacity_tonnes_per_slot": assumptions.pop("_haul_t"),
        "yield_t_per_ac": assumptions.pop("_yield_t"),
        "unknowns": unknowns,
        "assumptions": assumptions,
        "provenance": {
            "origin": "DERIVED",
            "demo": False,  # the router sets this from the request context
            "source_versions": source_versions,
            "window_refs": window_refs,
            "signals_mode": signals_mode,
        },
    }
    return snapshot
