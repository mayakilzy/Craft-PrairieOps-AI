"""Plan lifecycle: replan forking, typed changes, plan diffs and
data-driven outdated detection (ENGINES §3.4, P04-B6).

Replanning FORKS the immutable snapshot and applies typed changes
(machine outage, operator unavailability, readiness change, window
change, recorded performed work, replacement/additional resources). The
original snapshot and plan are never modified; the candidate carries the
parent link and an understandable diff.

Outdated detection is data-driven and compact (review-01 Task 4): the
snapshot stores canonical per-component input digests; at read time a
fresh capture with the same parameters is recomputed and compared, so
availability additions/changes/deletions, storage changes, field and
readiness changes, window/rule eligibility and elapsed scheduled slots
each mark the plan outdated with a named reason — without any
event-processing framework.

FARM_DATA replans RECONCILE with the live farm (review-01 Task 4): the
current P02 remaining acreage and live availability are recaptured,
performed acreage is never subtracted twice, elapsed slots are excluded
from eligibility, and hypothetical typed changes (readiness/window
overrides, unverified replacement resources) are preserved as explicit
scenario assumptions that can never become operational readiness.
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

# Typed changes that are REAL operational facts vs HYPOTHETICAL scenario
# assumptions (never operational readiness) — shared by fork and reconcile.
HYPOTHETICAL_CHANGES = (
    "readiness_changes",
    "window_changes",
    "additional_machines",
    "additional_operators",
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
    scenario = sorted(k for k in HYPOTHETICAL_CHANGES if changes.get(k))
    if scenario:
        # Hypothetical typed changes are explicit scenario assumptions —
        # even in a CASE fork they can never grant operational readiness.
        fork["provenance"].setdefault("scenario_assumptions", [])
        fork["provenance"]["scenario_assumptions"] = sorted(
            set(fork["provenance"]["scenario_assumptions"]) | set(scenario)
        )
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
        if not isinstance(o, dict):
            raise SnapshotInvalid(
                "each machine outage must be a JSON object", {"entry": str(o)[:80]}
            )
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
        if not isinstance(o, dict):
            raise SnapshotInvalid(
                "each operator unavailability must be a JSON object", {"entry": str(o)[:80]}
            )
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
        if not isinstance(c, dict):
            raise SnapshotInvalid(
                "each readiness change must be a JSON object", {"entry": str(c)[:80]}
            )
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
        if not isinstance(c, dict):
            raise SnapshotInvalid(
                "each window change must be a JSON object", {"entry": str(c)[:80]}
            )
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
        if not isinstance(m, dict):
            raise SnapshotInvalid(
                "each additional machine must be a JSON object", {"entry": str(m)[:80]}
            )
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
        if not isinstance(o, dict):
            raise SnapshotInvalid(
                "each additional operator must be a JSON object", {"entry": str(o)[:80]}
            )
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
    """Compact freshness check for FARM_DATA snapshots (review-01 Task 4).

    The snapshot's canonical per-component input digests are compared
    against a fresh recapture with the same build parameters: any drift
    — resource availability additions/changes/deletions, storage or
    transport changes, field/readiness/task changes, window and rule
    eligibility, newly relevant inputs within the captured planning
    scope — is named per component. Elapsed scheduled slots and signals
    mode changes are checked directly. Returns outdated reasons
    (empty = current). CASE snapshots are self-contained scenario inputs
    and never go stale by drift."""
    from sqlalchemy import select as sa_select

    from ..farm.models import Machine, OperatorResource, WorkTask

    if snapshot.get("source") != "FARM_DATA":
        return []
    now = as_utc(now) if now is not None else utcnow()
    reasons: list[str] = []

    # Specific state-version drift first (names the exact resource).
    versions = snapshot.get("provenance", {}).get("source_versions", {})
    for key, expected in versions.items():
        kind, _, ref = key.partition(":")
        model = {"task": WorkTask, "machine": Machine, "operator": OperatorResource}.get(kind)
        if model is None:
            continue
        current = session.scalar(
            sa_select(model.state_version).where(
                model.org_id == snapshot["org_id"], model.ref == ref
            )
        )
        if current is None:
            reasons.append(f"{key}:deleted")
        elif int(current) != int(expected):
            reasons.append(f"{key}:changed(v{expected}->v{current})")

    # Availability rows are not individually versioned in the snapshot:
    # availability additions/changes/deletions surface through the
    # fingerprint components (machines/operators/disruptions digests).
    try:
        fresh = _recapture(session, snapshot, signals_mode=signals_mode, now=now)
    except SnapshotInvalid:
        # The parent horizon itself is no longer plannable (e.g. fully
        # elapsed): keep the specific version reasons above.
        fresh = None
    if fresh is not None:
        captured = snapshot.get("provenance", {}).get("input_fingerprint", {})
        recaptured = fresh.get("provenance", {}).get("input_fingerprint", {})
        for component, digest in sorted(captured.items()):
            if component in recaptured and recaptured[component] != digest:
                reasons.append(f"planning_inputs_changed:{component}")

    # Elapsed scheduled slots (Task 4): the plan is time-fresh only until
    # the end of the slot containing its capture time.
    fresh_until = snapshot.get("provenance", {}).get("fresh_until")
    if fresh_until and now >= as_utc(
        dt.datetime.fromisoformat(str(fresh_until).replace("Z", "+00:00"))
    ):
        reasons.append("elapsed_scheduled_slots")
    if snapshot.get("provenance", {}).get("signals_mode") not in (None, signals_mode):
        reasons.append(
            f"signals_mode:changed({snapshot['provenance']['signals_mode']}->{signals_mode})"
        )
    return reasons


def _recapture(session, snapshot: dict, *, signals_mode: str, now: dt.datetime) -> dict | None:
    """Rebuild the live capture with the snapshot's original parameters
    (used by freshness detection and FARM_DATA replan reconciliation)."""
    from .snapshot import build_farm_snapshot

    params = dict(snapshot.get("provenance", {}).get("build_params") or {})
    if not params:
        return None
    # The recapture ALWAYS allows an elapsed horizon: freshness compares
    # the captured INPUTS against the live rows — expired windows drop out
    # of eligibility naturally, and a partially elapsed parent horizon must
    # still be recomputable (Task 4).
    return build_farm_snapshot(
        session,
        org_id=snapshot["org_id"],
        signals_mode=signals_mode,
        horizon_start=params.get("horizon_start"),
        horizon_hours=int(params.get("horizon_hours", 4)),
        slot_minutes=int(params.get("slot_minutes", 60)),
        operation=params.get("operation"),
        travel_setup_minutes=params.get("travel_setup_minutes"),
        yield_t_per_ac=params.get("yield_t_per_ac"),
        now=now,
        allow_elapsed=True,
    )


def reconcile_with_live(
    session,
    parent_snapshot: dict,
    changes: dict,
    *,
    signals_mode: str,
    now: dt.datetime | None = None,
) -> dict:
    """Build a replan candidate for a FARM_DATA parent by RECONCILING the
    live farm state instead of blindly forking the stale snapshot
    (review-01 Task 4):

    - current P02 remaining acreage and live resource availability are
      recaptured with the parent's build parameters;
    - the P03 window contract is revalidated (superseded rules, stale and
      expired windows authorize nothing);
    - elapsed slots drop out of task eligibility automatically (their
      windows have expired in the recapture);
    - caller-supplied ``performed_ac`` is interpreted as work performed
      since the parent plan; acreage ALREADY recorded in P02 (parent
      remaining − live remaining) is never subtracted twice, and newly
      recorded P02 completion is never ignored;
    - real typed changes (outages, operator unavailability) are applied
      directly; hypothetical typed changes (readiness/window overrides,
      unverified replacement resources) are applied but recorded as
      explicit scenario assumptions that block operational readiness.

    The parent snapshot itself is never modified.
    """
    now = as_utc(now) if now is not None else utcnow()
    live = _recapture(session, parent_snapshot, signals_mode=signals_mode, now=now)
    if live is None:
        raise SnapshotInvalid(
            "the parent snapshot carries no build parameters to reconcile against"
        )
    live = json.loads(json.dumps(live))  # the recapture is already a copy

    # Performed-work accounting: subtract only what P02 has NOT already
    # recorded since the parent (no double subtraction; no ignoring).
    parent_tasks = {t["id"]: t for t in parent_snapshot.get("tasks", [])}
    performed = changes.get("performed_ac") or {}
    if not isinstance(performed, dict):
        raise SnapshotInvalid("performed_ac must be an object of task ids to acres")
    reconciliation = {"performed_ac": {}}
    for task in live["tasks"]:
        parent = parent_tasks.get(task["id"])
        supplied = performed.get(task["id"])
        if parent is None:
            continue
        recorded_since = round(max(0.0, parent["remaining_area_ac"] - task["remaining_area_ac"]), 2)
        if supplied is not None:
            supplied = round(_positive(supplied, f"performed_ac for {task['id']}"), 2)
            additional = round(max(0.0, supplied - recorded_since), 2)
            if additional > task["remaining_area_ac"]:
                raise SnapshotInvalid(
                    f"performed work exceeds the remaining acreage of {task['id']}",
                    {
                        "task_id": task["id"],
                        "performed_ac": supplied,
                        "already_recorded_ac": recorded_since,
                        "remaining_ac": task["remaining_area_ac"],
                    },
                )
            task["remaining_area_ac"] = round(task["remaining_area_ac"] - additional, 2)
            reconciliation["performed_ac"][task["id"]] = {
                "supplied_ac": supplied,
                "already_recorded_in_p02_ac": recorded_since,
                "newly_subtracted_ac": additional,
            }
        elif recorded_since > 0:
            reconciliation["performed_ac"][task["id"]] = {
                "supplied_ac": None,
                "already_recorded_in_p02_ac": recorded_since,
                "newly_subtracted_ac": 0.0,
            }

    # The fork record must exist before the typed-change appliers run
    # (they record their changes into it).
    live["fork"] = {"parent_changes": {}, "note": "candidate replan reconciled with the live farm"}
    # Apply typed changes on the recaptured live snapshot. Real changes
    # land directly; hypothetical changes are tracked as scenario
    # assumptions (they never grant operational readiness).
    scenario: list[str] = []
    _apply_machine_outages(live, changes.get("machine_outages") or [])
    _apply_operator_unavailable(live, changes.get("operator_unavailable") or [])
    if changes.get("readiness_changes"):
        _apply_readiness_changes(live, changes["readiness_changes"])
        scenario.append("readiness_changes")
    if changes.get("window_changes"):
        _apply_window_changes(live, changes["window_changes"])
        scenario.append("window_changes")
    if changes.get("additional_machines"):
        _apply_additional_machines(live, changes["additional_machines"])
        scenario.append("additional_machines")
    if changes.get("additional_operators"):
        _apply_additional_operators(live, changes["additional_operators"])
        scenario.append("additional_operators")

    if scenario:
        live["provenance"]["scenario_assumptions"] = sorted(set(scenario))
    live["reconciliation"] = {
        **reconciliation,
        "as_of": now.isoformat(),
        "parent_snapshot_id": parent_snapshot.get("provenance", {}).get("parent_snapshot_id"),
        "note": "reconciled against live P02/P03 state; elapsed slots excluded by window expiry",
    }
    live["fork"]["parent_changes"] = {k: v for k, v in changes.items() if v}
    return live
