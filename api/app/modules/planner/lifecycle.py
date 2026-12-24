"""Plan lifecycle: replan forking, typed changes, plan diffs and
data-driven outdated detection (ENGINES §3.4, P04-B6).

Replanning FORKS the immutable snapshot and applies typed changes
(machine outage, operator unavailability, readiness change, window
change, recorded performed work, replacement/additional resources). The
original snapshot and plan are never modified; the candidate carries the
parent link and an understandable diff.

Outdated detection is data-driven (CONTRACTS §5 "farm.resource.updated /
farm.readiness.updated / signal.* → mark affected plan outdated"): the
snapshot stores the state versions of every captured task/machine/
operator and window reference; at read time any drift — or a window that
no longer passes the effective P03 eligibility check — marks the plan
outdated with a reason.
"""

from __future__ import annotations

import datetime as dt
import json

from ...clock import as_utc, utcnow
from .snapshot import (
    READINESS_VALUES,
    SnapshotInvalid,
    _capabilities,
    _positive,
    _slots,
)


def fork_snapshot(snapshot: dict, changes: dict) -> dict:
    """Apply typed changes to a FORK of the snapshot. The original dict is
    untouched; the fork keeps the parent's provenance and gains a
    ``fork`` record describing what changed and why."""
    fork = json.loads(json.dumps(snapshot))  # deep, immutable copy
    fork["fork"] = {"parent_changes": {}, "note": "candidate replan from typed changes"}
    _apply_machine_outages(fork, changes.get("machine_outages") or [])
    _apply_operator_unavailable(fork, changes.get("operator_unavailable") or [])
    _apply_readiness_changes(fork, changes.get("readiness_changes") or [])
    _apply_window_changes(fork, changes.get("window_changes") or [])
    _apply_performed_ac(fork, changes.get("performed_ac") or {})
    _apply_additional_machines(fork, changes.get("additional_machines") or [])
    _apply_additional_operators(fork, changes.get("additional_operators") or [])
    return fork


def _find_task(fork: dict, task_id: str) -> dict:
    for t in fork["tasks"]:
        if t["id"] == task_id:
            return t
    raise SnapshotInvalid(f"unknown task {task_id}", {"task_id": task_id})


def _find_machine(fork: dict, machine_id: str) -> dict:
    for m in fork["machines"]:
        if m["id"] == machine_id:
            return m
    raise SnapshotInvalid(f"unknown machine {machine_id}", {"machine_id": machine_id})


def _find_operator(fork: dict, operator_id: str) -> dict:
    for o in fork["operators"]:
        if o["id"] == operator_id:
            return o
    raise SnapshotInvalid(f"unknown operator {operator_id}", {"operator_id": operator_id})


def _outage_slots(fork: dict, ref: str, slots: list) -> list[int]:
    return _slots(slots, fork["slot_count"], "outage slots")


def _apply_machine_outages(fork: dict, outages: list) -> None:
    for o in outages:
        machine = _find_machine(fork, str(o.get("machine_id", "")))
        slots = _outage_slots(fork, machine["id"], o.get("slots") or [])
        machine["available_slots"] = [s for s in machine["available_slots"] if s not in slots]
        fork["disruptions"].append(
            {
                "resource_type": "MACHINE",
                "ref": machine["id"],
                "slots": slots,
                "cause": str(o.get("cause", "machine_outage"))[:200],
            }
        )
        fork["fork"]["parent_changes"].setdefault("machine_outages", []).append(
            {"machine_id": machine["id"], "slots": slots}
        )


def _apply_operator_unavailable(fork: dict, unavailable: list) -> None:
    for o in unavailable:
        operator = _find_operator(fork, str(o.get("operator_id", "")))
        slots = _outage_slots(fork, operator["id"], o.get("slots") or [])
        operator["available_slots"] = [s for s in operator["available_slots"] if s not in slots]
        fork["disruptions"].append(
            {
                "resource_type": "OPERATOR",
                "ref": operator["id"],
                "slots": slots,
                "cause": str(o.get("cause", "operator_unavailable"))[:200],
            }
        )
        fork["fork"]["parent_changes"].setdefault("operator_unavailable", []).append(
            {"operator_id": operator["id"], "slots": slots}
        )


def _apply_readiness_changes(fork: dict, changes: list) -> None:
    for c in changes:
        task = _find_task(fork, str(c.get("task_id", "")))
        readiness = str(c.get("readiness", "")).strip().upper()
        if readiness not in READINESS_VALUES:
            raise SnapshotInvalid(
                f"readiness must be one of {READINESS_VALUES}", {"task_id": task["id"]}
            )
        task["readiness"] = readiness
        fork["fork"]["parent_changes"].setdefault("readiness_changes", []).append(
            {"task_id": task["id"], "readiness": readiness}
        )


def _apply_window_changes(fork: dict, changes: list) -> None:
    for c in changes:
        task = _find_task(fork, str(c.get("task_id", "")))
        task["eligible_slots"] = _outage_slots(fork, task["id"], c.get("eligible_slots") or [])
        fork["fork"]["parent_changes"].setdefault("window_changes", []).append(
            {"task_id": task["id"], "eligible_slots": task["eligible_slots"]}
        )


def _apply_performed_ac(fork: dict, performed: dict) -> None:
    """Recorded performed work: reduces the remaining acreage so it is
    never scheduled again (T07). Over-completion is rejected."""
    for task_id, raw_acres in performed.items():
        task = _find_task(fork, str(task_id))
        acres = round(_positive(raw_acres, f"performed_ac for {task['id']}"), 2)
        if acres > task["remaining_area_ac"]:
            raise SnapshotInvalid(
                f"performed work exceeds the remaining acreage of {task['id']}",
                {
                    "task_id": task["id"],
                    "performed_ac": acres,
                    "remaining_ac": task["remaining_area_ac"],
                },
            )
        task["remaining_area_ac"] = round(task["remaining_area_ac"] - acres, 2)
        task["source"] = {**task["source"], "performed_ac_excluded": acres}
        fork["fork"]["parent_changes"].setdefault("performed_ac", {})[task["id"]] = acres


def _apply_additional_machines(fork: dict, machines: list) -> None:
    for m in machines:
        mid = str(m.get("id", "")).strip()
        if not mid:
            raise SnapshotInvalid("additional machine needs an id")
        if any(x["id"] == mid for x in fork["machines"]):
            raise SnapshotInvalid(f"duplicate machine id {mid}")
        fork["machines"].append(
            {
                "id": mid,
                "capabilities": _capabilities(m.get("capabilities"), f"machine {mid} capabilities"),
                "rate_ac_per_h": round(_positive(m.get("rate_ac_per_h"), f"machine {mid} rate"), 2),
                "available_slots": _outage_slots(fork, mid, m.get("available_slots") or []),
                "source": {"kind": "replan", "role": "replacement/additional resource"},
            }
        )
        fork["fork"]["parent_changes"].setdefault("additional_machines", []).append(mid)


def _apply_additional_operators(fork: dict, operators: list) -> None:
    for o in operators:
        oid = str(o.get("id", "")).strip()
        if not oid:
            raise SnapshotInvalid("additional operator needs an id")
        if any(x["id"] == oid for x in fork["operators"]):
            raise SnapshotInvalid(f"duplicate operator id {oid}")
        fork["operators"].append(
            {
                "id": oid,
                "capabilities": _capabilities(
                    o.get("capabilities"), f"operator {oid} capabilities"
                ),
                "available_slots": _outage_slots(fork, oid, o.get("available_slots") or []),
                "max_scheduled_hours": round(
                    _positive(o.get("max_scheduled_hours"), f"operator {oid} max hours"), 2
                ),
                "source": {"kind": "replan", "role": "replacement/additional resource"},
            }
        )
        fork["fork"]["parent_changes"].setdefault("additional_operators", []).append(oid)


def diff_plans(previous: dict, candidate: dict) -> dict:
    """Understandable difference between two plan results: added, removed
    and reassigned assignments plus remaining acreage by task."""

    def _key(a: dict) -> tuple:
        return (a["task_id"], a["slot"])

    old_by_key = {_key(a): a for a in previous["assignments"]}
    new_by_key = {_key(a): a for a in candidate["assignments"]}
    added = [new_by_key[k] for k in sorted(set(new_by_key) - set(old_by_key))]
    removed = [old_by_key[k] for k in sorted(set(old_by_key) - set(new_by_key))]
    reassigned = []
    for k in sorted(set(old_by_key) & set(new_by_key)):
        a, b = old_by_key[k], new_by_key[k]
        if (a["machine_id"], a["operator_id"], a["area_ac"]) != (
            b["machine_id"],
            b["operator_id"],
            b["area_ac"],
        ):
            reassigned.append(
                {
                    "task_id": b["task_id"],
                    "slot": b["slot"],
                    "from": {
                        "machine_id": a["machine_id"],
                        "operator_id": a["operator_id"],
                        "area_ac": a["area_ac"],
                    },
                    "to": {
                        "machine_id": b["machine_id"],
                        "operator_id": b["operator_id"],
                        "area_ac": b["area_ac"],
                    },
                }
            )
    return {
        "added": added,
        "removed": removed,
        "reassigned": reassigned,
        "fulfilled_ac": {
            "previous": previous["totals"]["fulfilled_ac"],
            "candidate": candidate["totals"]["fulfilled_ac"],
        },
        # Remaining acreage after the candidate plan, per task.
        "remaining_ac_by_task": {u["task_id"]: u["unmet_ac"] for u in candidate["unmet"]},
    }


def detect_outdated(
    session, snapshot: dict, *, signals_mode: str, now: dt.datetime | None = None
) -> list[str]:
    """Data-driven freshness check for FARM_DATA snapshots: compare the
    captured task/machine/operator/window state versions against the live
    rows and re-check each window against the effective P03 eligibility.
    Returns a list of outdated reasons (empty = current)."""
    from sqlalchemy import select as sa_select

    from ..farm.models import Machine, OperatorResource, WorkTask
    from ..signals.eligibility import effective_window_eligibility
    from ..signals.models import WeatherSignal, WorkWindowAssessment

    if snapshot.get("source") != "FARM_DATA":
        return []  # case snapshots are self-contained
    now = as_utc(now) if now is not None else utcnow()
    reasons: list[str] = []
    versions = snapshot.get("provenance", {}).get("source_versions", {})
    for key, expected in versions.items():
        kind, _, ref = key.partition(":")
        if kind == "task":
            current = session.scalar(
                sa_select(WorkTask.state_version).where(
                    WorkTask.org_id == snapshot["org_id"], WorkTask.ref == ref
                )
            )
        elif kind == "machine":
            current = session.scalar(
                sa_select(Machine.state_version).where(
                    Machine.org_id == snapshot["org_id"], Machine.ref == ref
                )
            )
        elif kind == "operator":
            current = session.scalar(
                sa_select(OperatorResource.state_version).where(
                    OperatorResource.org_id == snapshot["org_id"], OperatorResource.ref == ref
                )
            )
        else:
            continue
        if current is None:
            reasons.append(f"{key}:deleted")
        elif int(current) != int(expected):
            reasons.append(f"{key}:changed(v{expected}->v{current})")

    window_refs = snapshot.get("provenance", {}).get("window_refs", {})
    if window_refs:
        rows = list(
            session.scalars(
                sa_select(WorkWindowAssessment).where(
                    WorkWindowAssessment.id.in_(list(window_refs))
                )
            )
        )
        by_id = {r.id: r for r in rows}
        signal_ids = {r.signal_id for r in rows if r.signal_id}
        origins = (
            {
                s.id: s.origin
                for s in session.scalars(
                    sa_select(WeatherSignal).where(WeatherSignal.id.in_(signal_ids))
                )
            }
            if signal_ids
            else {}
        )
        for wid, expected_version in window_refs.items():
            row = by_id.get(wid)
            if row is None:
                reasons.append(f"window:{wid[:8]}:deleted")
                continue
            if int(row.state_version) != int(expected_version):
                reasons.append(f"window:{wid[:8]}:changed")
                continue
            effective = effective_window_eligibility(
                row, now=now, mode=signals_mode, signal_origin=origins.get(row.signal_id)
            )
            if not effective["execution_ready"]:
                reasons.append(
                    f"window:{wid[:8]}:no_longer_execution_eligible("
                    + ",".join(effective["reasons"])
                    + ")"
                )
    if snapshot.get("provenance", {}).get("signals_mode") not in (None, signals_mode):
        reasons.append(
            f"signals_mode:changed({snapshot['provenance']['signals_mode']}->{signals_mode})"
        )
    return reasons
