"""Independent hard-constraint verifier (ENGINES §3.2, P04-B5).

Deliberately shares NO state or code path with the planner: it re-derives
every constraint from the immutable snapshot alone and validates the
assignments as untrusted data. The planner's reported success is never
trusted; a corrupted schedule is rejected with structured violations.

Pure functions over (snapshot, assignments) → verification record.
"""

from __future__ import annotations

import math

from .snapshot import slot_bounds

# Violation codes (structured, stable API surface).
V_SLOT_OUT_OF_RANGE = "SLOT_OUT_OF_HORIZON"
V_TASK_NOT_ELIGIBLE = "TASK_NOT_ELIGIBLE_IN_SLOT"
V_TASK_UNKNOWN = "TASK_UNKNOWN_REF"
V_TASK_NOT_READY = "READINESS_NOT_CONFIRMED"
V_MACHINE_UNKNOWN = "MACHINE_UNKNOWN_REF"
V_MACHINE_UNAVAILABLE = "MACHINE_NOT_AVAILABLE_IN_SLOT"
V_MACHINE_NOT_CAPABLE = "MACHINE_NOT_CAPABLE"
V_MACHINE_DOUBLE_BOOKED = "MACHINE_DOUBLE_BOOKED"
V_OPERATOR_UNKNOWN = "OPERATOR_UNKNOWN_REF"
V_OPERATOR_UNAVAILABLE = "OPERATOR_NOT_AVAILABLE_IN_SLOT"
V_OPERATOR_NOT_CAPABLE = "OPERATOR_NOT_CAPABLE"
V_OPERATOR_DOUBLE_BOOKED = "OPERATOR_DOUBLE_BOOKED"
V_OPERATOR_HOURS = "OPERATOR_HOURS_EXCEEDED"
V_FIELD_SLOT_DOUBLE_MACHINE = "FIELD_SLOT_DOUBLE_MACHINE"
V_NONPOSITIVE_AREA = "NONPOSITIVE_AREA"
V_AREA_OVER_REMAINING = "AREA_OVER_REMAINING"
V_CAPACITY = "MACHINE_CAPACITY_EXCEEDED"
V_DISRUPTION = "DISRUPTION_VIOLATION"
V_STORAGE = "STORAGE_TONNES_EXCEEDED"
V_HAUL = "HAUL_TONNES_EXCEEDED"
V_UNKNOWN_FIELD = "ASSIGNMENT_FIELD_MISMATCH"
V_NON_FINITE_AREA = "NON_FINITE_AREA"
V_SLOT_TIME_MISMATCH = "SLOT_TIME_MISMATCH"
V_CASE_NOT_OPERATIONAL = "CASE_SCENARIO_NOT_OPERATIONAL"


def verify(snapshot: dict, assignments: list[dict]) -> dict:
    """Validate proposed assignments against the immutable snapshot.

    Returns ``{verified, violations, summary, execution_ready, blocking}``.
    ``verified`` is False on ANY hard-constraint violation. An empty
    schedule on a feasible problem is trivially verified (it is the
    honest no-work result — the planner reports unmet work separately).
    ``execution_ready`` additionally requires the verification to pass
    AND no unmodeled critical constraints AND confirmed readiness.
    """
    tasks = {t["id"]: t for t in snapshot["tasks"]}
    machines = {m["id"]: m for m in snapshot["machines"]}
    operators = {o["id"]: o for o in snapshot["operators"]}
    slot_minutes = snapshot["slot_minutes"]
    travel = snapshot.get("travel_setup_minutes")
    # Canonical slot bounds, computed once for timestamp consistency checks.
    bounds_by_slot = {b["slot"]: b for b in slot_bounds(snapshot)}
    # Conservative productive minutes per slot: travel/setup is deducted
    # from every assignment's capacity (documented rounding down).
    productive_minutes = slot_minutes if travel is None else max(0.0, slot_minutes - float(travel))
    disruptions: dict[tuple[str, str], set[int]] = {}
    for d in snapshot.get("disruptions", []):
        disruptions.setdefault((d["resource_type"], d["ref"]), set()).update(d["slots"])

    violations: list[dict] = []
    booked: dict[tuple[str, int], str] = {}  # (machine_id, slot) -> task_id
    operator_booked: dict[tuple[str, int], str] = {}
    field_slot: dict[tuple[str, int], str] = {}  # (field_ref, slot) -> (task, machine)
    operator_minutes: dict[str, float] = {}
    per_task_area: dict[str, float] = dict.fromkeys(tasks, 0.0)
    tonnes_total = 0.0
    tonnes_per_slot: dict[int, float] = {}

    for a in assignments:
        task = tasks.get(a.get("task_id"))
        if task is None:
            violations.append(_v(V_TASK_UNKNOWN, {"task_id": a.get("task_id")}))
            continue
        slot = a.get("slot")
        if (
            not isinstance(slot, int)
            or isinstance(slot, bool)
            or not 0 <= slot < snapshot["slot_count"]
        ):
            violations.append(
                _v(V_SLOT_OUT_OF_RANGE, {"task_id": task["id"], "slot": a.get("slot")})
            )
            continue
        machine = machines.get(a.get("machine_id"))
        if machine is None:
            violations.append(_v(V_MACHINE_UNKNOWN, {"machine_id": a.get("machine_id")}))
            continue
        operator = operators.get(a.get("operator_id"))
        if operator is None:
            violations.append(_v(V_OPERATOR_UNKNOWN, {"operator_id": a.get("operator_id")}))
            continue
        area = a.get("area_ac")
        if not isinstance(area, (int, float)) or isinstance(area, bool):
            violations.append(
                _v(V_NONPOSITIVE_AREA, {"task_id": task["id"], "slot": slot, "area_ac": area})
            )
            continue
        if not math.isfinite(area):
            violations.append(
                _v(V_NON_FINITE_AREA, {"task_id": task["id"], "slot": slot, "area_ac": area})
            )
            continue
        if area <= 0:
            violations.append(
                _v(V_NONPOSITIVE_AREA, {"task_id": task["id"], "slot": slot, "area_ac": area})
            )
            continue
        if task["readiness"] != "READY":
            violations.append(
                _v(V_TASK_NOT_READY, {"task_id": task["id"], "readiness": task["readiness"]})
            )
        # Timestamps, when provided, must be the canonical slot bounds for
        # the assignment's slot index (Task 2).
        bounds = bounds_by_slot[slot]
        for key, expected in (("slot_start", bounds["start"]), ("slot_end", bounds["end"])):
            provided = a.get(key)
            if provided is None:
                continue
            try:
                provided_dt = _parse_ts(provided)
            except (TypeError, ValueError):
                violations.append(
                    _v(V_SLOT_TIME_MISMATCH, {"task_id": task["id"], "slot": slot, key: provided})
                )
            else:
                if provided_dt != expected:
                    violations.append(
                        _v(
                            V_SLOT_TIME_MISMATCH,
                            {"task_id": task["id"], "slot": slot, key: provided},
                        )
                    )
        if slot not in task["eligible_slots"]:
            violations.append(_v(V_TASK_NOT_ELIGIBLE, {"task_id": task["id"], "slot": slot}))
        if task.get("field_ref") and a.get("field_ref") not in (None, task["field_ref"]):
            violations.append(
                _v(V_UNKNOWN_FIELD, {"task_id": task["id"], "field_ref": a.get("field_ref")})
            )
        if slot not in machine["available_slots"]:
            violations.append(
                _v(V_MACHINE_UNAVAILABLE, {"machine_id": machine["id"], "slot": slot})
            )
        if task["required_capability"] not in machine["capabilities"]:
            violations.append(
                _v(V_MACHINE_NOT_CAPABLE, {"machine_id": machine["id"], "task_id": task["id"]})
            )
        if slot not in operator["available_slots"]:
            violations.append(
                _v(V_OPERATOR_UNAVAILABLE, {"operator_id": operator["id"], "slot": slot})
            )
        if task["required_capability"] not in operator["capabilities"]:
            violations.append(
                _v(V_OPERATOR_NOT_CAPABLE, {"operator_id": operator["id"], "task_id": task["id"]})
            )
        if slot in disruptions.get(("MACHINE", machine["id"]), set()):
            violations.append(_v(V_DISRUPTION, {"machine_id": machine["id"], "slot": slot}))
        if slot in disruptions.get(("OPERATOR", operator["id"]), set()):
            violations.append(_v(V_DISRUPTION, {"operator_id": operator["id"], "slot": slot}))

        m_key = (machine["id"], slot)
        if m_key in booked:
            violations.append(
                _v(
                    V_MACHINE_DOUBLE_BOOKED,
                    {
                        "machine_id": machine["id"],
                        "slot": slot,
                        "first_task": booked[m_key],
                        "second_task": task["id"],
                    },
                )
            )
        else:
            booked[m_key] = task["id"]
        o_key = (operator["id"], slot)
        if o_key in operator_booked:
            violations.append(
                _v(
                    V_OPERATOR_DOUBLE_BOOKED,
                    {
                        "operator_id": operator["id"],
                        "slot": slot,
                        "first_task": operator_booked[o_key],
                        "second_task": task["id"],
                    },
                )
            )
        else:
            operator_booked[o_key] = task["id"]
        # Field-level conflict: the booking key is the FIELD, not the
        # task — two distinct tasks on one field may not have two machines
        # in the same slot (Task 2).
        f_key = (task["field_ref"], slot)
        if f_key in field_slot:
            violations.append(
                _v(
                    V_FIELD_SLOT_DOUBLE_MACHINE,
                    {
                        "field_ref": task["field_ref"],
                        "slot": slot,
                        "tasks": [field_slot[f_key][0], task["id"]],
                        "machines": [field_slot[f_key][1], machine["id"]],
                    },
                )
            )
        else:
            field_slot[f_key] = (task["id"], machine["id"])

        capacity = math.floor(machine["rate_ac_per_h"] * productive_minutes / 60.0 * 100) / 100
        if area > capacity + 1e-9:
            violations.append(
                _v(
                    V_CAPACITY,
                    {
                        "machine_id": machine["id"],
                        "slot": slot,
                        "area_ac": area,
                        "capacity_ac": capacity,
                    },
                )
            )
        # Unrounded accumulation (pre-merge Maintenance D): rounding after
        # each assignment could conceal over-completion; the totals are
        # compared exactly (assignments themselves are 2-decimal).
        per_task_area[task["id"]] += area
        # Operator time: the full slot plus setup share (conservative).
        operator_minutes[operator["id"]] = (
            operator_minutes.get(operator["id"], 0.0)
            + slot_minutes
            + (float(travel) if travel else 0.0)
        )
        yield_t = snapshot.get("yield_t_per_ac")
        if yield_t is not None:
            tonnes_total += area * float(yield_t)
            tonnes_per_slot[slot] = tonnes_per_slot.get(slot, 0.0) + area * float(yield_t)

    for tid, area in per_task_area.items():
        if area > tasks[tid]["remaining_area_ac"] + 1e-9:
            violations.append(
                _v(
                    V_AREA_OVER_REMAINING,
                    {
                        "task_id": tid,
                        "assigned_ac": area,
                        "remaining_ac": tasks[tid]["remaining_area_ac"],
                    },
                )
            )
    for oid, minutes in operator_minutes.items():
        limit = operators[oid]["max_scheduled_hours"] * 60.0
        if minutes > limit + 1e-9:
            violations.append(
                _v(
                    V_OPERATOR_HOURS,
                    {"operator_id": oid, "scheduled_minutes": minutes, "limit_minutes": limit},
                )
            )
    if (
        snapshot.get("storage_capacity_tonnes") is not None
        and snapshot.get("yield_t_per_ac") is not None
    ):
        if tonnes_total > snapshot["storage_capacity_tonnes"] + 1e-9:
            violations.append(
                _v(
                    V_STORAGE,
                    {
                        "tonnes": round(tonnes_total, 4),
                        "capacity_tonnes": snapshot["storage_capacity_tonnes"],
                    },
                )
            )
    haul = snapshot.get("haul_capacity_tonnes_per_slot")
    if haul is not None and snapshot.get("yield_t_per_ac") is not None:
        for slot, tonnes in sorted(tonnes_per_slot.items()):
            if tonnes > haul + 1e-9:
                violations.append(
                    _v(V_HAUL, {"slot": slot, "tonnes": round(tonnes, 4), "capacity_tonnes": haul})
                )

    verified = not violations
    unknowns = list(snapshot.get("unknowns", []))
    not_ready = [t["id"] for t in snapshot["tasks"] if t["readiness"] != "READY"]
    # Operational readiness exists ONLY for live farm data: a fully
    # specified synthetic CASE scenario demonstrates VERIFIED FEASIBILITY,
    # never a real operationally ready farm plan (Task 3). A replan with
    # hypothetical typed changes (readiness/window overrides, unverified
    # replacement resources) is a scenario, not an operational candidate.
    scenario_assumptions = snapshot.get("provenance", {}).get("scenario_assumptions") or []
    is_live = snapshot.get("source") == "FARM_DATA" and not scenario_assumptions
    execution_ready = bool(verified and not unknowns and not not_ready and assignments and is_live)
    blocking = list(unknowns)
    if snapshot.get("source") == "CASE":
        blocking.append(V_CASE_NOT_OPERATIONAL)
    if scenario_assumptions:
        blocking.append("HYPOTHETICAL_CHANGES_APPLIED:" + ",".join(sorted(scenario_assumptions)))
    if not_ready:
        blocking.extend(f"READINESS_NOT_CONFIRMED:{t}" for t in not_ready)
    return {
        "verified": verified,
        "violations": violations,
        "execution_ready": execution_ready,
        "blocking": blocking if not execution_ready else [],
        "summary": {
            "assignments": len(assignments),
            "per_task_ac": {tid: round(a, 2) for tid, a in per_task_area.items()},
            "machine_slots": {
                f"{mid}@{slot}": task for (mid, slot), task in sorted(booked.items())
            },
            "operator_minutes": {oid: round(m, 1) for oid, m in sorted(operator_minutes.items())},
            "tonnes_total": round(tonnes_total, 4)
            if snapshot.get("yield_t_per_ac") is not None
            else None,
        },
    }


def _v(code: str, detail: dict) -> dict:
    return {"code": code, "detail": detail}


def _parse_ts(value):
    import datetime as dt

    return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
