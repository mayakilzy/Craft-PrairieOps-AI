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
    if not isinstance(tasks_raw, list):
        raise SnapshotInvalid("tasks must be a list of task objects")
    if not isinstance(machines_raw, list):
        raise SnapshotInvalid("machines must be a list of machine objects")
    if not isinstance(operators_raw, list):
        raise SnapshotInvalid("operators must be a list of operator objects")
    if not tasks_raw:
        raise SnapshotInvalid("at least one task is required")

    task_ids: set[str] = set()
    tasks = []
    for t in tasks_raw:
        if not isinstance(t, dict):
            raise SnapshotInvalid("each task must be a JSON object", {"entry": str(t)[:80]})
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
                "operation": str(t.get("operation", case.get("operation", "HARVEST")))
                .strip()
                .upper(),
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
        if not isinstance(m, dict):
            raise SnapshotInvalid("each machine must be a JSON object", {"entry": str(m)[:80]})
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
        if not isinstance(o, dict):
            raise SnapshotInvalid("each operator must be a JSON object", {"entry": str(o)[:80]})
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
        if not isinstance(d, dict):
            raise SnapshotInvalid("each disruption must be a JSON object", {"entry": str(d)[:80]})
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
    available only when FULLY covered by an AVAILABLE interval; ANY
    overlap (including partial) with an UNAVAILABLE interval removes it
    and records a disruption entry.

    The disruption entries use the planner's ONE canonical structure —
    ``{"slots": [int, ...], "cause": str}`` — the same shape the case
    path produces and the engine/verifier consume. The caller adds
    ``resource_type``/``ref`` for the canonical snapshot form."""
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
    grouped: dict[str, list[int]] = {}
    for slot, cause in sorted(unavailable.items()):
        grouped.setdefault(cause, []).append(slot)
    return sorted(available - set(unavailable)), [
        {"slots": slots, "cause": cause} for cause, slots in sorted(grouped.items())
    ]


def _align_forward(moment: dt.datetime, slot_minutes: int) -> dt.datetime:
    """Align a timestamp to the next slot boundary (midnight-based, so
    non-hourly slot lengths behave identically). Alignment only ever
    moves FORWARD — an explicit planning start is never silently moved
    backward — and an already-aligned timestamp stays unchanged."""
    midnight = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    boundary_count = (moment - midnight) / dt.timedelta(minutes=slot_minutes)
    import math as _math

    boundaries = _math.ceil(boundary_count)
    aligned = midnight + dt.timedelta(minutes=slot_minutes * boundaries)
    if aligned < moment:  # defensive: never backward
        aligned += dt.timedelta(minutes=slot_minutes)
    return aligned.replace(tzinfo=moment.tzinfo)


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
    allow_elapsed: bool = False,
    usable_storage_tonnes: Any = None,
    haul_capacity_tonnes_per_slot: Any = None,
) -> dict:
    """Capture the live P02 farm data + P03 window contract into one
    immutable snapshot (execution-oriented: only effectively
    execution-eligible confirmed windows grant scheduling permissions).

    Fail-closed defaults: a machine/operator with no explicit AVAILABLE
    availability interval is NOT schedulable; storage/haul/yield/travel are
    unmodeled (they block execution-readiness, never capacity) unless
    supplied or represented in the data. Elapsed time is never scheduled:
    the horizon must start in the future (unless ``allow_elapsed`` is set
    for a replan reconciliation, where elapsed slots are excluded from
    task eligibility instead). Horizon alignment only ever moves an
    explicit start FORWARD to the next slot boundary.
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
    from ..signals.models import OperationRule, WeatherSignal, WorkWindowAssessment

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
        # When none exists, the next slot boundary from now is used so a
        # plan can still be produced (with honest no-window unmet work).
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
    start = _align_forward(as_utc(start), slot_minutes)
    if start < now and not allow_elapsed:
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
    # Freshness horizon: the plan stays time-fresh until the end of the
    # slot containing `now` — after that, scheduled slots have elapsed and
    # the plan is outdated (Task 4).
    fresh_until = _align_forward(now, slot_minutes)
    if fresh_until <= now:
        fresh_until += dt.timedelta(minutes=slot_minutes)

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
    # Only current-active rule versions authorize work: a confirmed window
    # resting on a superseded/deactivated rule version is not a permission
    # (Task 3 — the rule resolves the operation and crop applicability).
    active_rules = list(
        session.scalars(
            sa_select(OperationRule).where(OperationRule.org_id == org_id, OperationRule.active)
        )
    )
    rules_by_id_version = {(r.rule_id, r.version): r for r in active_rules}
    current_active_version: dict[str, int] = {}
    for r in active_rules:
        current_active_version[r.rule_id] = max(current_active_version.get(r.rule_id, 0), r.version)
    window_refs: dict[str, int] = {}
    effective_windows: dict[str, list[dict]] = {}
    for w in window_rows:
        effective = effective_window_eligibility(
            w, now=now, mode=signals_mode, signal_origin=signal_origins.get(w.signal_id)
        )
        if not effective["execution_ready"]:
            continue
        rule = rules_by_id_version.get((w.rule_id, w.rule_version))
        if rule is None or rule.version != current_active_version.get(rule.rule_id):
            continue
        window_refs[w.id] = w.state_version
        effective_windows.setdefault(w.field_id, []).append(
            {
                "start": as_utc(w.slot_start_at),
                "end": as_utc(w.slot_end_at),
                "rule_id": rule.rule_id,
                "rule_version": rule.version,
                "operation": rule.operation,
                "crop_codes": sorted(json.loads(rule.crop_codes_json or '["*"]')),
            }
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
    skipped_tasks: list[dict] = []
    for t in task_rows:
        field = fields.get(t.field_id)
        if field is None:
            continue
        if field.state != "ACTIVE":
            # Archived field: never authorizes work — recorded transparently.
            skipped_tasks.append({"task_id": t.ref, "reason": "FIELD_ARCHIVED"})
            continue
        task_windows = effective_windows.get(t.field_id, [])
        eligible: set[int] = set()
        for s in slots:
            # Explicit temporal guard (pre-merge Maintenance A): a slot
            # that has already STARTED is never schedulable, even when its
            # confirmed window is still technically valid — a started
            # slot cannot be executed at its original full capacity.
            # Excluding the started slot entirely is the accepted P04
            # policy; CASE replay keeps its explicitly historical timeline.
            if s["start"] < now:
                continue
            inside_task_bounds = (
                t.window_start_at is None or as_utc(t.window_start_at) <= s["start"]
            ) and (t.window_end_at is None or s["end"] <= as_utc(t.window_end_at))
            if not inside_task_bounds:
                continue
            for w in task_windows:
                # A window authorizes only a compatible task: same
                # operation, crop applicable (or "*") — Task 3.
                if w["operation"] != t.operation:
                    continue
                if "*" not in w["crop_codes"] and (field.crop_code or "") not in w["crop_codes"]:
                    continue
                if w["start"] <= s["start"] and s["end"] <= w["end"]:
                    eligible.add(s["slot"])
                    break
        tasks.append(
            {
                "id": t.ref,
                "field_ref": field.ref,
                "operation": t.operation,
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
    storage_interpretation = "UNMODELED"
    if usable_storage_tonnes is not None:
        # Explicit confirmed usable (free) storage — supplied by an
        # authorized caller who knows the current occupancy (Maintenance C).
        constraints_supplied["storage_capacity_tonnes"] = _positive(
            usable_storage_tonnes, "usable_storage_tonnes"
        )
        storage_interpretation = "explicitly supplied usable (free) storage capacity"
    elif storage_rows and yield_t_per_ac is not None:
        storage_total = sum(float(r.capacity_tonnes) for r in storage_rows if r.kind == "STORAGE")
        if storage_total > 0:
            # Nominal recorded tonnage is used as the usable budget only as
            # an EXPLICIT recorded assumption (occupied tonnage is not
            # tracked) — never silently (Task 3).
            constraints_supplied["storage_capacity_tonnes"] = storage_total
            storage_interpretation = (
                "nominal recorded STORAGE tonnage treated as free capacity "
                "(explicit assumption — occupied tonnage is not tracked)"
            )
    haul_interpretation = (
        "UNMODELED — TRANSPORT vehicle capacity is not per-slot throughput; "
        "supply haul_capacity_tonnes_per_slot explicitly to model it"
    )
    if haul_capacity_tonnes_per_slot is not None:
        # Explicit per-slot haul throughput — the validated way to model
        # transport for operational planning (Maintenance C).
        constraints_supplied["haul_capacity_tonnes_per_slot"] = _positive(
            haul_capacity_tonnes_per_slot, "haul_capacity_tonnes_per_slot"
        )
        haul_interpretation = "explicitly supplied per-slot haul throughput"
    # TRANSPORT vehicle capacity is NOT per-slot throughput: the haul
    # constraint stays unmodeled unless explicitly supplied (Task 3).
    unknowns, assumptions = _constraint_inputs(
        {k: v for k, v in constraints_supplied.items() if v is not None},
        slot_minutes=slot_minutes,
        assumptions={
            "source": "farm data capture",
            "storage_interpretation": storage_interpretation,
            "haul_interpretation": haul_interpretation,
        },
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
        "skipped_tasks": skipped_tasks,
        "provenance": {
            "origin": "DERIVED",
            "demo": False,  # the router sets this from the request context
            "source_versions": source_versions,
            "window_refs": window_refs,
            "signals_mode": signals_mode,
            "as_of": now.isoformat(),
            "fresh_until": fresh_until.isoformat(),
            # Task 4 freshness: recompute-with-same-parameters support.
            "build_params": {
                "horizon_start": start.isoformat(),
                "horizon_hours": horizon_hours,
                "slot_minutes": slot_minutes,
                "operation": operation,
                "travel_setup_minutes": travel_setup_minutes,
                "yield_t_per_ac": yield_t_per_ac,
                "usable_storage_tonnes": usable_storage_tonnes,
                "haul_capacity_tonnes_per_slot": haul_capacity_tonnes_per_slot,
                "allow_elapsed": allow_elapsed,
            },
            "input_fingerprint": _fingerprint_components(
                {
                    "tasks": tasks,
                    "machines": machines,
                    "operators": operators,
                    "disruptions": machine_disruptions,
                    "windows": sorted((k, v) for k, v in window_refs.items()),
                    "storage": [
                        [r.ref, r.kind, float(r.capacity_tonnes), r.status]
                        for r in sorted(storage_rows, key=lambda r: r.ref)
                    ],
                }
            ),
        },
    }
    return snapshot


def _fingerprint_components(components: dict) -> dict[str, str]:
    """Canonical per-component digests of the captured planning inputs
    (Task 4). Compact freshness: a fresh capture with the same parameters
    must reproduce every component digest; a differing component names
    exactly what went stale. No event-processing framework — the digest is
    computed from the same normalization code the snapshot uses."""

    def _digest(value) -> str:
        import hashlib

        canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode()).hexdigest()[:16]

    return {name: _digest(value) for name, value in components.items()}
