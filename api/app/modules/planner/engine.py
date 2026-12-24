"""P04 planning engine: deterministic greedy baseline + bounded
first-improvement local search (ENGINES §3.3, P04-B3/B4, review-01 Tasks 2+5).

Lexicographic objective:
1. maximize weighted fulfilled acreage (task priority as weight);
2. minimize the supplied soft cost (machine/operator hourly costs) —
   only when those inputs are explicitly provided;
3. deterministic tie-break: the lexicographically SMALLEST stable
   assignment signature (documented ordering; equal-objective candidates
   converge to one canonical schedule).

The improvement engine is a transparent bounded search — no external
solver dependency, no randomness: candidate moves are enumerated lazily
in a deterministic order and the FIRST strictly improving move is
accepted. Every accepted candidate — INCLUDING the greedy baseline
before it becomes the incumbent — is validated by the INDEPENDENT
verifier; an invalid baseline falls back to the (trivially verified)
empty schedule with honest reasons rather than publishing an invalid
schedule. The deadline cooperatively bounds baseline construction, move
enumeration and reinsertion; on budget exhaustion the result is the
best INDEPENDENTLY VERIFIED feasible solution with an honest TIMEOUT
status — optimality is never claimed because it is never established.

Numeric policy (review-01 Task 2): assignment areas and per-slot
capacities are rounded DOWN to 0.01 ac so a rounded capacity never
exceeds the actual machine, storage or haul budget; storage/haul
budgets are tracked as raw floats (no intermediate rounding that could
create false feasibility) and rounded only for reporting.
"""

from __future__ import annotations

import math
import time

from .snapshot import slot_bounds
from .verifier import verify

SOLVER_NAME = "deterministic-greedy+first-improvement"
SOLVER_VERSION = 2
DEFAULT_TIME_LIMIT_S = 5.0
DEFAULT_MAX_ITERATIONS = 2000
# Documented numeric tolerance: areas are compared/rounded at 0.01 ac.
AREA_EPS = 1e-9


class _Deadline:
    """Cooperative wall-clock budget shared by every engine phase."""

    def __init__(self, time_limit_s: float):
        self.started = time.monotonic()
        self.limit = max(0.05, float(time_limit_s))

    def exceeded(self) -> bool:
        return time.monotonic() - self.started > self.limit


def _floor_ac(value: float) -> float:
    """Round DOWN at 2 decimals — a rounded quantity never exceeds the
    actual budget (Task 2)."""
    return math.floor(round(value, 6) * 100) / 100


class _State:
    """Mutable booking state used by the greedy constructor and moves.

    Booking keys use FIELD identity (``field_ref``, slot) for the
    one-machine-per-field-slot rule (Task 2): two distinct tasks on one
    field share the key. Machine and operator bookings remain keyed by
    resource identity.
    """

    def __init__(self, snapshot: dict):
        self.snapshot = snapshot
        self.tasks = {t["id"]: dict(t) for t in snapshot["tasks"]}
        self.machines = {m["id"]: dict(m) for m in snapshot["machines"]}
        self.operators = {o["id"]: dict(o) for o in snapshot["operators"]}
        self.slot_minutes = snapshot["slot_minutes"]
        travel = snapshot.get("travel_setup_minutes")
        self.travel_minutes = float(travel) if travel is not None else 0.0
        self.productive_minutes = max(0.0, self.slot_minutes - self.travel_minutes)
        self.disruptions: dict[tuple[str, str], set[int]] = {}
        for d in snapshot.get("disruptions", []):
            self.disruptions.setdefault((d["resource_type"], d["ref"]), set()).update(d["slots"])
        self.assignments: list[dict] = []
        self.remaining: dict[str, float] = {
            tid: float(t["remaining_area_ac"]) for tid, t in self.tasks.items()
        }
        self.machine_busy: dict[tuple[str, int], str] = {}
        self.operator_busy: dict[tuple[str, int], str] = {}
        self.field_slot_taken: dict[tuple[str, int], str] = {}  # (field_ref, slot) -> machine
        self.operator_minutes: dict[str, float] = {}
        self.costs = snapshot.get("costs") or {}
        # Why work went unmet — filled by the constructors so the reported
        # reasons name the actually-identified blocking constraint (Task 5).
        self.blockers: dict[str, set[str]] = {}
        # Storage/haul budgets when modeled (both require a yield
        # conversion — the snapshot builder guarantees None otherwise).
        # Tracked as RAW floats: no intermediate rounding (Task 2).
        self.yield_t_per_ac = snapshot.get("yield_t_per_ac")
        storage_t = snapshot.get("storage_capacity_tonnes")
        self.storage_remaining_tonnes = (
            float(storage_t) if storage_t is not None and self.yield_t_per_ac is not None else None
        )
        haul_t = snapshot.get("haul_capacity_tonnes_per_slot")
        self.haul_remaining_tonnes: dict[int, float] | None = (
            {s: float(haul_t) for s in range(snapshot["slot_count"])}
            if haul_t is not None and self.yield_t_per_ac is not None
            else None
        )

    def _blocked(self, task_id: str, reason: str) -> None:
        self.blockers.setdefault(task_id, set()).add(reason)

    # -- queries ---------------------------------------------------------
    def machine_free(self, machine_id: str, slot: int, field_ref: str) -> bool:
        return (
            (machine_id, slot) not in self.machine_busy
            and (field_ref, slot) not in self.field_slot_taken
            and slot in self.machines[machine_id]["available_slots"]
            and slot not in self.disruptions.get(("MACHINE", machine_id), set())
        )

    def operator_free(self, operator_id: str, slot: int) -> bool:
        if (operator_id, slot) in self.operator_busy:
            return False
        if slot not in self.operators[operator_id]["available_slots"]:
            return False
        if slot in self.disruptions.get(("OPERATOR", operator_id), set()):
            return False
        limit = self.operators[operator_id]["max_scheduled_hours"] * 60.0
        used = self.operator_minutes.get(operator_id, 0.0)
        return used + self.slot_minutes + self.travel_minutes <= limit + AREA_EPS

    def capacity_ac(self, machine_id: str, slot: int | None = None) -> float:
        """Per-assignment capacity: machine work-rate × productive minutes
        (floored at 0.01 ac — never above the actual budget), additionally
        bounded by the modeled storage and per-slot haul budgets converted
        back from tonnes via the yield input."""
        rate = float(self.machines[machine_id]["rate_ac_per_h"])
        area = rate * self.productive_minutes / 60.0
        if self.yield_t_per_ac is not None:
            if self.storage_remaining_tonnes is not None:
                area = min(area, self.storage_remaining_tonnes / float(self.yield_t_per_ac))
            if self.haul_remaining_tonnes is not None and slot is not None:
                area = min(area, self.haul_remaining_tonnes[slot] / float(self.yield_t_per_ac))
        return _floor_ac(area)

    def assign(
        self, task_id: str, machine_id: str, operator_id: str, slot: int, area: float
    ) -> dict:
        area = _floor_ac(area)
        self.remaining[task_id] = round(self.remaining[task_id] - area, 2)
        field_ref = self.tasks[task_id].get("field_ref", task_id)
        self.machine_busy[(machine_id, slot)] = task_id
        self.operator_busy[(operator_id, slot)] = task_id
        self.field_slot_taken[(field_ref, slot)] = machine_id
        self.operator_minutes[operator_id] = (
            self.operator_minutes.get(operator_id, 0.0) + self.slot_minutes + self.travel_minutes
        )
        if self.yield_t_per_ac is not None:
            tonnes = area * float(self.yield_t_per_ac)
            if self.storage_remaining_tonnes is not None:
                self.storage_remaining_tonnes -= tonnes
            if self.haul_remaining_tonnes is not None:
                self.haul_remaining_tonnes[slot] -= tonnes
        bounds = self.bounds[slot]
        record = {
            "task_id": task_id,
            "field_ref": field_ref,
            "slot": slot,
            "slot_start": bounds["start"].isoformat(),
            "slot_end": bounds["end"].isoformat(),
            "machine_id": machine_id,
            "operator_id": operator_id,
            "area_ac": area,
        }
        self.assignments.append(record)
        return record

    @property
    def bounds(self) -> list[dict]:
        cached = getattr(self, "_bounds", None)
        if cached is None:
            cached = slot_bounds(self.snapshot)
            self._bounds = cached
        return cached


def _machine_order(state: _State, slot: int, capability: str) -> list[str]:
    """Deterministic candidate machines: highest rate first, then stable
    id — 'available matching capacity, then tie by stable ID'."""
    candidates = [
        m["id"]
        for m in state.machines.values()
        if capability in m["capabilities"] and slot in m["available_slots"]
    ]
    return sorted(candidates, key=lambda mid: (-state.machines[mid]["rate_ac_per_h"], mid))


def _operator_order(state: _State, slot: int, capability: str) -> list[str]:
    candidates = [
        o["id"]
        for o in state.operators.values()
        if capability in o["capabilities"] and slot in o["available_slots"]
    ]
    return sorted(candidates)


def _task_order(state: _State) -> list[dict]:
    """Priority first, then earliest closing eligible window, then stable
    id — the documented greedy order (ENGINES §3.3)."""

    def key(t: dict) -> tuple:
        closing = t["eligible_slots"][-1] if t["eligible_slots"] else state.snapshot["slot_count"]
        return (-t["priority"], closing, t["id"])

    return sorted(state.tasks.values(), key=key)


def _fill_task(state: _State, task: dict, deadline: _Deadline) -> None:
    """Greedily schedule one task's remaining work (shared by the baseline
    constructor and post-move reinsertion). Records WHY work stayed unmet
    so the reported reasons name the blocking constraint (Task 5)."""
    task_id = task["id"]
    for slot in task["eligible_slots"]:
        if state.remaining[task_id] <= AREA_EPS:
            return
        while state.remaining[task_id] > AREA_EPS:
            if deadline.exceeded():
                state._blocked(task_id, "TIME_BUDGET_EXHAUSTED")
                return
            pair = _find_pair(state, task, slot)
            if pair is None:
                break
            machine_id, operator_id = pair
            area = min(state.remaining[task_id], state.capacity_ac(machine_id, slot))
            if area <= AREA_EPS:
                # The machine fits but a tonnage budget left no productive
                # capacity — name the binding constraint precisely.
                if (
                    state.yield_t_per_ac is not None
                    and state.storage_remaining_tonnes is not None
                    and state.storage_remaining_tonnes <= AREA_EPS
                ):
                    state._blocked(task_id, "STORAGE_TONNES_LIMIT")
                elif (
                    state.yield_t_per_ac is not None
                    and state.haul_remaining_tonnes is not None
                    and state.haul_remaining_tonnes.get(slot, 0.0) <= AREA_EPS
                ):
                    state._blocked(task_id, "HAUL_TONNES_LIMIT")
                break
            raw = state.machines[machine_id]["rate_ac_per_h"] * state.productive_minutes / 60.0
            if (
                area < min(state.remaining[task_id], raw) - AREA_EPS
                and state.yield_t_per_ac is not None
            ):
                # A tonnage budget — not the machine — capped this
                # assignment: name the binding constraint (Task 5).
                if (
                    state.storage_remaining_tonnes is not None
                    and state.storage_remaining_tonnes / float(state.yield_t_per_ac)
                    <= raw + AREA_EPS
                ):
                    state._blocked(task_id, "STORAGE_TONNES_LIMIT")
                elif (
                    state.haul_remaining_tonnes is not None
                    and state.haul_remaining_tonnes.get(slot, 0.0) / float(state.yield_t_per_ac)
                    <= raw + AREA_EPS
                ):
                    state._blocked(task_id, "HAUL_TONNES_LIMIT")
            state.assign(task_id, machine_id, operator_id, slot, area)


def _find_pair(state: _State, task: dict, slot: int) -> tuple[str, str] | None:
    """Find a free (machine, operator) pair for the task in the slot, or
    None — recording the specific reason none was found (Task 5)."""
    task_id = task["id"]
    field_ref = task.get("field_ref", task_id)
    capability = task["required_capability"]
    capable_machines = [m for m in state.machines.values() if capability in m["capabilities"]]
    capable_operators = [o for o in state.operators.values() if capability in o["capabilities"]]
    if not capable_machines:
        state._blocked(task_id, "NO_CAPABLE_MACHINE")
        return None
    if not capable_operators:
        state._blocked(task_id, "NO_CAPABLE_OPERATOR")
        return None
    found_free_machine = False
    for machine_id in _machine_order(state, slot, capability):
        if not state.machine_free(machine_id, slot, field_ref):
            continue
        found_free_machine = True
        for operator_id in _operator_order(state, slot, capability):
            if state.operator_free(operator_id, slot):
                return machine_id, operator_id
            state._blocked(
                task_id,
                "OPERATOR_HOURS_EXHAUSTED"
                if state.operator_minutes.get(operator_id, 0.0) > AREA_EPS
                else "OPERATOR_BUSY",
            )
    if not found_free_machine:
        state._blocked(task_id, "MACHINE_CAPACITY_COMMITTED")
    return None


def greedy_baseline(snapshot: dict, deadline: _Deadline | None = None) -> _State:
    """Deterministic greedy baseline with split work across slots."""
    deadline = deadline or _Deadline(DEFAULT_TIME_LIMIT_S)
    state = _State(snapshot)
    for task in _task_order(state):
        if task["readiness"] != "READY":
            continue
        if deadline.exceeded():
            state._blocked(task["id"], "TIME_BUDGET_EXHAUSTED")
            break
        _fill_task(state, task, deadline)
    return state


def _objective(state: _State) -> tuple[tuple, tuple]:
    """Lexicographic objective as (tiers, signature): tiers maximize
    (weighted fulfilled acreage, then negative supplied soft cost); the
    signature is the deterministic tie-break and prefers the SMALLEST
    stable assignment signature (Task 5)."""
    weighted = 0.0
    for a in state.assignments:
        weighted += a["area_ac"] * state.tasks[a["task_id"]]["priority"]
    soft_cost = 0.0
    if (
        state.costs.get("machine_hourly_cost") is not None
        or state.costs.get("operator_hourly_cost") is not None
    ):
        machine_cost = float(state.costs.get("machine_hourly_cost") or 0.0)
        operator_cost = float(state.costs.get("operator_hourly_cost") or 0.0)
        soft_cost = round(
            len(state.assignments)
            * (state.slot_minutes + state.travel_minutes)
            / 60.0
            * (machine_cost + operator_cost),
            2,
        )
    tiers = (round(weighted, 2), -soft_cost)
    signature = tuple(
        sorted(
            (a["task_id"], a["slot"], a["machine_id"], a["operator_id"], a["area_ac"])
            for a in state.assignments
        )
    )
    return tiers, signature


def _clone_state(snapshot: dict, assignments: list[dict]) -> _State:
    """Rebuild mutable state from a verified assignment list (the moves
    operate on plain lists of assignment records)."""
    state = _State(snapshot)
    for a in assignments:
        state.assign(a["task_id"], a["machine_id"], a["operator_id"], a["slot"], a["area_ac"])
    return state


def _reinsert_unmet(state: _State, deadline: _Deadline) -> None:
    """Deterministically try to schedule remaining work after a move
    (same order as the greedy baseline)."""
    for task in _task_order(state):
        if task["readiness"] != "READY" or state.remaining[task["id"]] <= AREA_EPS:
            continue
        if deadline.exceeded():
            state._blocked(task["id"], "TIME_BUDGET_EXHAUSTED")
            return
        _fill_task(state, task, deadline)


def _candidate_moves(state: _State, deadline: _Deadline):
    """LAZY deterministic move menu (a generator — no eager construction
    of a large move list when the budget dies mid-enumeration, Task 5).
    Each move is applied to a CLONE; the resulting candidate is verified
    before it can be accepted."""
    assignments = sorted(
        state.assignments,
        key=lambda a: (a["task_id"], a["slot"], a["machine_id"], a["operator_id"]),
    )
    for a in assignments:
        if deadline.exceeded():
            return
        task = state.tasks[a["task_id"]]
        field_ref = a["field_ref"]
        # SHIFT the assignment to another eligible slot for the task.
        for slot in task["eligible_slots"]:
            if deadline.exceeded():
                return
            if slot == a["slot"]:
                continue
            if not state.machine_free(a["machine_id"], slot, field_ref):
                continue
            if (a["operator_id"], slot) in state.operator_busy:
                continue
            if slot not in state.operators[a["operator_id"]]["available_slots"]:
                continue
            if slot in state.disruptions.get(("OPERATOR", a["operator_id"]), set()):
                continue
            yield {"kind": "SHIFT", "assignment": a, "to_slot": slot}
        # REASSIGN to another machine/operator pair in the same slot. The
        # pre-filter RELEASES this assignment's own booking first: a
        # machine currently booked by THIS task in this slot — including
        # the assignment's own machine — is a valid target because the
        # move takes that booking away (Task 5). Keeping the machine and
        # changing the OPERATOR is the case that frees a scarce operator.
        for machine_id in _machine_order(state, a["slot"], task["required_capability"]):
            if deadline.exceeded():
                return
            current_holder = state.machine_busy.get((machine_id, a["slot"]))
            if current_holder is not None and current_holder != a["task_id"]:
                continue
            if a["slot"] not in state.machines[machine_id]["available_slots"]:
                continue
            if a["slot"] in state.disruptions.get(("MACHINE", machine_id), set()):
                continue
            for operator_id in _operator_order(state, a["slot"], task["required_capability"]):
                if operator_id == a["operator_id"]:
                    continue
                if (operator_id, a["slot"]) in state.operator_busy:
                    # booked by this very assignment: released by the move
                    if state.operator_busy[(operator_id, a["slot"])] != a["task_id"]:
                        continue
                if not state.operator_free(operator_id, a["slot"]):
                    continue
                yield {
                    "kind": "REASSIGN",
                    "assignment": a,
                    "machine_id": machine_id,
                    "operator_id": operator_id,
                }
                break
        # REMOVE one assignment (frees capacity/hours for other tasks),
        # then greedily reinsert all remaining work.
        yield {"kind": "REMOVE", "assignment": a}


def _apply_move(state: _State, move: dict, deadline: _Deadline) -> _State:
    """Apply one move to a cloned state, then deterministically reinsert
    unmet work — the compound move that lets a shift free a slot for
    another task. The clone books blindly; the independent verifier gates
    whether the candidate may be accepted."""
    a = move["assignment"]

    def _is(x: dict) -> bool:
        return (
            x["task_id"] == a["task_id"]
            and x["slot"] == a["slot"]
            and x["machine_id"] == a["machine_id"]
            and x["operator_id"] == a["operator_id"]
        )

    kept = [x for x in state.assignments if not _is(x)]
    new = _clone_state(state.snapshot, kept)
    if move["kind"] == "SHIFT":
        new.assign(a["task_id"], a["machine_id"], a["operator_id"], move["to_slot"], a["area_ac"])
    elif move["kind"] == "REASSIGN":
        new.assign(a["task_id"], move["machine_id"], move["operator_id"], a["slot"], a["area_ac"])
    # REMOVE: the freed area is already back in `remaining` via the clone.
    _reinsert_unmet(new, deadline)
    return new


def _unmet_reasons(state: _State, task_id: str) -> list[str]:
    task = state.tasks[task_id]
    if state.remaining[task_id] <= AREA_EPS:
        return []
    reasons: list[str] = []
    if task["readiness"] != "READY":
        reasons.append("READINESS_NOT_CONFIRMED")
    if not task["eligible_slots"]:
        reasons.append("NO_ELIGIBLE_WINDOW")
    blockers = state.blockers.get(task_id, set())
    # Name the constraints that actually blocked work, in a stable order
    # (Task 5); fall back to the generic reason only when none was
    # identified.
    for code in (
        "STORAGE_TONNES_LIMIT",
        "HAUL_TONNES_LIMIT",
        "OPERATOR_HOURS_EXHAUSTED",
        "NO_CAPABLE_MACHINE",
        "NO_CAPABLE_OPERATOR",
        "MACHINE_CAPACITY_COMMITTED",
        "OPERATOR_BUSY",
        "TIME_BUDGET_EXHAUSTED",
    ):
        if code in blockers:
            reasons.append(code)
    if state.remaining[task_id] < task["remaining_area_ac"]:
        reasons.append("PARTIAL_CAPACITY")
    if not reasons:
        reasons.append("RESOURCE_UNAVAILABLE")
    # De-duplicate while preserving the stable order.
    return list(dict.fromkeys(reasons))


def _snapshot_totals(snapshot: dict, state: _State) -> dict:
    by_task: dict[str, float] = {}
    fulfilled = 0.0
    for a in state.assignments:
        # Unrounded accumulation (pre-merge Maintenance D): reported
        # totals are rounded for display only, never during accumulation,
        # so over-completion cannot hide behind per-step rounding.
        by_task[a["task_id"]] = by_task.get(a["task_id"], 0.0) + a["area_ac"]
        fulfilled += a["area_ac"]
    for tid in state.tasks:
        if tid not in by_task:
            by_task[tid] = 0.0
    unmet = sum(state.remaining.values())
    weighted = sum(by_task[tid] * state.tasks[tid]["priority"] for tid in state.tasks)
    return {
        "fulfilled_ac": round(fulfilled, 2),
        "unmet_ac": round(unmet, 2),
        "weighted_fulfilled_ac": round(weighted, 2),
        "by_task_ac": {tid: round(area, 2) for tid, area in by_task.items()},
    }


def _result_block(snapshot: dict, state: _State) -> dict:
    verification = verify(snapshot, state.assignments)
    totals = _snapshot_totals(snapshot, state)
    unmet = [
        {
            "task_id": tid,
            "unmet_ac": round(state.remaining[tid], 2),
            "reasons": _unmet_reasons(state, tid),
        }
        for tid in sorted(state.tasks)
        if state.remaining[tid] > AREA_EPS
    ]
    status = "OK"
    if totals["fulfilled_ac"] <= AREA_EPS:
        status = "NO_FEASIBLE_PLAN"
    elif unmet:
        status = "PARTIAL"
    return {
        "status": status,
        "assignments": sorted(
            state.assignments,
            key=lambda a: (a["slot"], a["task_id"], a["machine_id"]),
        ),
        "unmet": unmet,
        "totals": totals,
        "verification": verification,
    }


def _better(tiers: tuple, signature: tuple, current_tiers: tuple, current_signature: tuple) -> bool:
    """Improvement test with the documented tie-break direction: higher
    tiers win; on equal tiers the SMALLER stable signature wins (Task 5)."""
    if tiers > current_tiers:
        return True
    return tiers == current_tiers and signature < current_signature


def solve(
    snapshot: dict,
    *,
    time_limit_s: float = DEFAULT_TIME_LIMIT_S,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
) -> dict:
    """Greedy baseline followed by bounded deterministic improvement.

    The returned record carries BOTH solutions, the solver metadata
    (name/version/status/iterations/limits), the lexicographic objective
    and the INDEPENDENT verification of the final solution. No optimality
    claim is made: the search reports convergence, the iteration cap or a
    timeout, honestly. If the greedy baseline itself fails independent
    verification, the incumbent falls back to the (trivially verified)
    empty schedule — an invalid schedule is never published (Task 2).
    """
    deadline = _Deadline(time_limit_s)
    baseline_state = greedy_baseline(snapshot, deadline)
    baseline_report = verify(snapshot, baseline_state.assignments)
    baseline_invalid_reasons: list[str] = []
    baseline_invalid_diagnostics: dict | None = None
    if baseline_report["verified"]:
        baseline_state_incumbent = baseline_state
    else:
        # Safe verified fallback: schedule nothing, explain everything.
        # The INVALID state is never exposed downstream as a valid
        # baseline (pre-merge Maintenance D): the published `baseline`
        # block is the verified fallback, and the invalid state's
        # diagnostics are preserved SEPARATELY for analysis.
        baseline_invalid_reasons = [v["code"] for v in baseline_report["violations"]]
        baseline_invalid_diagnostics = {
            "verification": baseline_report,
            "totals": _snapshot_totals(snapshot, baseline_state),
        }
        baseline_state_incumbent = _State(snapshot)

    baseline = _result_block(snapshot, baseline_state_incumbent)
    baseline_tiers, baseline_signature = _objective(baseline_state_incumbent)

    current = baseline_state_incumbent
    current_tiers, current_signature = baseline_tiers, baseline_signature
    iterations = 0
    moves_evaluated = 0
    status = "CONVERGED"
    while iterations < max_iterations:
        if deadline.exceeded():
            status = "TIMEOUT"
            break
        improved = False
        for move in _candidate_moves(current, deadline):
            moves_evaluated += 1
            if deadline.exceeded():
                status = "TIMEOUT"
                break
            candidate = _apply_move(current, move, deadline)
            candidate_verification = verify(snapshot, candidate.assignments)
            if not candidate_verification["verified"]:
                continue
            candidate_tiers, candidate_signature = _objective(candidate)
            if _better(candidate_tiers, candidate_signature, current_tiers, current_signature):
                current = candidate
                current_tiers, current_signature = candidate_tiers, candidate_signature
                improved = True
                break
        iterations += 1
        # Honest TIMEOUT (pre-merge Maintenance D): the deadline can
        # expire inside the lazy generator (no further move yielded) or
        # during reinsertion — the loop then ends normally with
        # improved=False, which must still report TIMEOUT, not CONVERGED.
        if deadline.exceeded():
            status = "TIMEOUT"
        if status == "TIMEOUT" or not improved:
            if not improved and status != "TIMEOUT":
                status = "CONVERGED"
            break
    if iterations >= max_iterations and status == "CONVERGED":
        status = "ITERATION_LIMIT"

    improved_block = _result_block(snapshot, current)
    final_tiers, _ = _objective(current)
    costs_supplied = (snapshot.get("costs") or {}).get("machine_hourly_cost") is not None or (
        snapshot.get("costs") or {}
    ).get("operator_hourly_cost") is not None
    return {
        "status": improved_block["status"],
        "baseline": baseline,
        "baseline_objective": {
            "weighted_fulfilled_ac": baseline_tiers[0],
            "soft_cost": -baseline_tiers[1] if costs_supplied else None,
        },
        "assignments": improved_block["assignments"],
        "unmet": improved_block["unmet"],
        "totals": improved_block["totals"],
        "objective": {
            "weighted_fulfilled_ac": final_tiers[0],
            "soft_cost": -final_tiers[1] if costs_supplied else None,
        },
        "verification": improved_block["verification"],
        "solver": {
            "name": SOLVER_NAME,
            "version": SOLVER_VERSION,
            "status": status,
            "iterations": iterations,
            "moves_evaluated": moves_evaluated,
            "time_limit_s": deadline.limit,
            "elapsed_ms": round((time.monotonic() - deadline.started) * 1000, 1),
            "improved_over_baseline": final_tiers > baseline_tiers,
            "optimality_claimed": False,
            "baseline_invalid_reasons": baseline_invalid_reasons,
        },
        # Separately preserved diagnostics of an invalid baseline — the
        # `baseline` block itself is always a VERIFIED solution (Maintenance D).
        "baseline_invalid_diagnostics": baseline_invalid_diagnostics,
        "execution_ready": improved_block["verification"]["execution_ready"],
        "blocking": improved_block["verification"]["blocking"],
    }
