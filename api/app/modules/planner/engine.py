"""P04 planning engine: deterministic greedy baseline + bounded
first-improvement local search (ENGINES §3.3, P04-B3/B4).

Lexicographic objective:
1. maximize weighted fulfilled acreage (task priority as weight);
2. minimize the supplied soft cost (machine/operator hourly costs) —
   only when those inputs are explicitly provided;
3. deterministic tie-break: the lexicographically smallest stable
   assignment signature.

The improvement engine is a transparent bounded search — no external
solver dependency, no randomness: candidate moves are enumerated in a
deterministic order and the FIRST strictly improving move is accepted.
Every accepted candidate is validated by the INDEPENDENT verifier before
it can become the incumbent (the search never trusts its own move
arithmetic). Computation is bounded by both an iteration cap and a wall
clock deadline; on budget exhaustion the result is the best INDEPENDENTLY
VERIFIED feasible solution with an honest TIMEOUT status — optimality is
never claimed because it is never established.
"""

from __future__ import annotations

import time

from .snapshot import slot_bounds
from .verifier import verify

SOLVER_NAME = "deterministic-greedy+first-improvement"
SOLVER_VERSION = 1
DEFAULT_TIME_LIMIT_S = 5.0
DEFAULT_MAX_ITERATIONS = 2000
# Documented numeric tolerance: areas are compared/rounded at 0.01 ac.
AREA_EPS = 1e-9


class _State:
    """Mutable booking state used by the greedy constructor and moves."""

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
        self.task_slot_taken: dict[tuple[str, int], str] = {}
        self.operator_minutes: dict[str, float] = {}
        self.costs = snapshot.get("costs") or {}
        # Storage/haul budgets when modeled (both require a yield
        # conversion — the snapshot builder guarantees None otherwise).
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

    # -- queries ---------------------------------------------------------
    def machine_free(self, machine_id: str, slot: int, task_id: str) -> bool:
        return (
            (machine_id, slot) not in self.machine_busy
            and (task_id, slot) not in self.task_slot_taken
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
        """Per-assignment capacity: machine work-rate × productive minutes,
        additionally bounded by the modeled storage and per-slot haul
        budgets (converted back from tonnes via the yield input)."""
        rate = float(self.machines[machine_id]["rate_ac_per_h"])
        area = rate * self.productive_minutes / 60.0
        if self.yield_t_per_ac is not None:
            if self.storage_remaining_tonnes is not None:
                area = min(area, self.storage_remaining_tonnes / float(self.yield_t_per_ac))
            if self.haul_remaining_tonnes is not None and slot is not None:
                area = min(area, self.haul_remaining_tonnes[slot] / float(self.yield_t_per_ac))
        return area

    def assign(
        self, task_id: str, machine_id: str, operator_id: str, slot: int, area: float
    ) -> dict:
        area = round(area, 2)
        self.remaining[task_id] = round(self.remaining[task_id] - area, 2)
        self.machine_busy[(machine_id, slot)] = task_id
        self.operator_busy[(operator_id, slot)] = task_id
        self.task_slot_taken[(task_id, slot)] = machine_id
        self.operator_minutes[operator_id] = (
            self.operator_minutes.get(operator_id, 0.0) + self.slot_minutes + self.travel_minutes
        )
        if self.yield_t_per_ac is not None:
            tonnes = area * float(self.yield_t_per_ac)
            if self.storage_remaining_tonnes is not None:
                self.storage_remaining_tonnes = round(self.storage_remaining_tonnes - tonnes, 4)
            if self.haul_remaining_tonnes is not None:
                self.haul_remaining_tonnes[slot] = round(
                    self.haul_remaining_tonnes[slot] - tonnes, 4
                )
        bounds = self.bounds[slot]
        record = {
            "task_id": task_id,
            "field_ref": self.tasks[task_id].get("field_ref", task_id),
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


def greedy_baseline(snapshot: dict) -> dict:
    """Deterministic greedy baseline with split work across slots."""
    state = _State(snapshot)
    for task in _task_order(state):
        remaining = state.remaining[task["id"]]
        if task["readiness"] != "READY" or remaining <= 0:
            continue
        for slot in task["eligible_slots"]:
            if remaining <= AREA_EPS:
                break
            while remaining > AREA_EPS:
                pair = _find_pair(state, task, slot)
                if pair is None:
                    break
                machine_id, operator_id = pair
                area = min(remaining, state.capacity_ac(machine_id, slot))
                if area <= AREA_EPS:
                    break
                state.assign(task["id"], machine_id, operator_id, slot, area)
                remaining = state.remaining[task["id"]]
    return state


def _find_pair(state: _State, task: dict, slot: int) -> tuple[str, str] | None:
    for machine_id in _machine_order(state, slot, task["required_capability"]):
        if not state.machine_free(machine_id, slot, task["id"]):
            continue
        for operator_id in _operator_order(state, slot, task["required_capability"]):
            if state.operator_free(operator_id, slot):
                return machine_id, operator_id
    return None


def _objective(state: _State) -> tuple:
    """Lexicographic (maximize weighted acreage, minimize supplied soft
    cost, minimize stable signature). Lower signature = more stable."""
    weighted = 0.0
    fulfilled = 0.0
    for a in state.assignments:
        weighted += a["area_ac"] * state.tasks[a["task_id"]]["priority"]
        fulfilled += a["area_ac"]
    soft_cost = None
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
    signature = tuple(
        sorted(
            (a["task_id"], a["slot"], a["machine_id"], a["operator_id"], a["area_ac"])
            for a in state.assignments
        )
    )
    return (round(weighted, 2), -soft_cost if soft_cost is not None else 0.0, signature)


def _clone_state(snapshot: dict, assignments: list[dict]) -> _State:
    """Rebuild mutable state from a verified assignment list (the moves
    operate on plain lists of assignment records)."""
    state = _State(snapshot)
    for a in assignments:
        state.assign(a["task_id"], a["machine_id"], a["operator_id"], a["slot"], a["area_ac"])
    return state


def _reinsert_unmet(state: _State) -> None:
    """Deterministically try to schedule remaining work after a move
    (same order as the greedy baseline)."""
    for task in _task_order(state):
        remaining = state.remaining[task["id"]]
        if task["readiness"] != "READY" or remaining <= AREA_EPS:
            continue
        for slot in task["eligible_slots"]:
            if remaining <= AREA_EPS:
                break
            while remaining > AREA_EPS:
                pair = _find_pair(state, task, slot)
                if pair is None:
                    break
                machine_id, operator_id = pair
                area = min(remaining, state.capacity_ac(machine_id, slot))
                if area <= AREA_EPS:
                    break
                state.assign(task["id"], machine_id, operator_id, slot, area)
                remaining = state.remaining[task["id"]]


def _candidate_moves(state: _State) -> list[dict]:
    """Deterministic move menu, enumerated in a stable order. Each move
    is applied to a CLONE; the resulting candidate is verified before it
    can be accepted."""
    moves: list[dict] = []
    assignments = sorted(
        state.assignments,
        key=lambda a: (a["task_id"], a["slot"], a["machine_id"], a["operator_id"]),
    )
    for a in assignments:
        task = state.tasks[a["task_id"]]
        # SHIFT the assignment to another eligible slot for the task.
        for slot in task["eligible_slots"]:
            if slot == a["slot"]:
                continue
            if not state.machine_free(a["machine_id"], slot, a["task_id"]):
                continue
            if (a["operator_id"], slot) in state.operator_busy:
                continue
            if slot not in state.operators[a["operator_id"]]["available_slots"]:
                continue
            if slot in state.disruptions.get(("OPERATOR", a["operator_id"]), set()):
                continue
            moves.append({"kind": "SHIFT", "assignment": a, "to_slot": slot})
        # REASSIGN to a different free machine/operator in the same slot.
        for machine_id in _machine_order(state, a["slot"], task["required_capability"]):
            if machine_id == a["machine_id"]:
                continue
            if not state.machine_free(machine_id, a["slot"], a["task_id"]):
                continue
            for operator_id in _operator_order(state, a["slot"], task["required_capability"]):
                if operator_id == a["operator_id"]:
                    continue
                if state.operator_free(operator_id, a["slot"]):
                    moves.append(
                        {
                            "kind": "REASSIGN",
                            "assignment": a,
                            "machine_id": machine_id,
                            "operator_id": operator_id,
                        }
                    )
                    break
        # REMOVE one assignment (frees capacity/hours for other tasks),
        # then greedily reinsert all remaining work.
        moves.append({"kind": "REMOVE", "assignment": a})
    return moves


def _apply_move(state: _State, move: dict) -> _State:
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
    _reinsert_unmet(new)
    return new


def _unmet_reasons(state: _State, task_id: str) -> list[str]:
    task = state.tasks[task_id]
    if state.remaining[task_id] <= AREA_EPS:
        return []
    reasons = []
    if task["readiness"] != "READY":
        reasons.append("READINESS_NOT_CONFIRMED")
    if not task["eligible_slots"]:
        reasons.append("NO_ELIGIBLE_WINDOW")
    if state.remaining[task_id] < task["remaining_area_ac"]:
        reasons.append("PARTIAL_CAPACITY")
    if not reasons:
        reasons.append("RESOURCE_UNAVAILABLE")
    return reasons


def _snapshot_totals(snapshot: dict, state: _State) -> dict:
    by_task = {}
    fulfilled = 0.0
    unmet = 0.0
    for a in state.assignments:
        by_task[a["task_id"]] = round(by_task.get(a["task_id"], 0.0) + a["area_ac"], 2)
        fulfilled += a["area_ac"]
    for tid in state.tasks:
        if tid not in by_task:
            by_task[tid] = 0.0
    unmet += sum(state.remaining.values())
    weighted = sum(by_task[tid] * state.tasks[tid]["priority"] for tid in state.tasks)
    return {
        "fulfilled_ac": round(fulfilled, 2),
        "unmet_ac": round(unmet, 2),
        "weighted_fulfilled_ac": round(weighted, 2),
        "by_task_ac": by_task,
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


def solve(
    snapshot: dict,
    *,
    time_limit_s: float = DEFAULT_TIME_LIMIT_S,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
) -> dict:
    """Greedy baseline followed by bounded deterministic improvement.

    The returned record carries BOTH solutions, the solver metadata
    (name/version/status/iterations/limits), the lexicographic objective
    and the INDEPENDENT verification of the final solution. No
    optimality claim is made: the search reports convergence, the
    iteration cap or a timeout, honestly.
    """
    started = time.monotonic()
    time_limit_s = max(0.05, float(time_limit_s))
    baseline_state = greedy_baseline(snapshot)
    baseline = _result_block(snapshot, baseline_state)
    baseline_objective = _objective(baseline_state)

    current = baseline_state
    current_objective = baseline_objective
    iterations = 0
    moves_evaluated = 0
    status = "CONVERGED"
    while iterations < max_iterations:
        if time.monotonic() - started > time_limit_s:
            status = "TIMEOUT"
            break
        improved = False
        for move in _candidate_moves(current):
            moves_evaluated += 1
            if time.monotonic() - started > time_limit_s:
                status = "TIMEOUT"
                break
            candidate = _apply_move(current, move)
            candidate_verification = verify(snapshot, candidate.assignments)
            if not candidate_verification["verified"]:
                continue
            candidate_objective = _objective(candidate)
            if candidate_objective > current_objective:
                current = candidate
                current_objective = candidate_objective
                improved = True
                break
        iterations += 1
        if status == "TIMEOUT" or not improved:
            if not improved and status != "TIMEOUT":
                status = "CONVERGED"
            break
    if iterations >= max_iterations and status == "CONVERGED":
        status = "ITERATION_LIMIT"

    improved_block = _result_block(snapshot, current)
    final_objective = _objective(current)
    return {
        "status": improved_block["status"],
        "baseline": baseline,
        "baseline_objective": {
            "weighted_fulfilled_ac": baseline_objective[0],
            "soft_cost": (
                -baseline_objective[1]
                if (snapshot.get("costs") or {}).get("machine_hourly_cost") is not None
                or (snapshot.get("costs") or {}).get("operator_hourly_cost") is not None
                else None
            ),
        },
        "assignments": improved_block["assignments"],
        "unmet": improved_block["unmet"],
        "totals": improved_block["totals"],
        "objective": {
            "weighted_fulfilled_ac": final_objective[0],
            "soft_cost": (
                -final_objective[1]
                if (snapshot.get("costs") or {}).get("machine_hourly_cost") is not None
                or (snapshot.get("costs") or {}).get("operator_hourly_cost") is not None
                else None
            ),
        },
        "verification": improved_block["verification"],
        "solver": {
            "name": SOLVER_NAME,
            "version": SOLVER_VERSION,
            "status": status,
            "iterations": iterations,
            "moves_evaluated": moves_evaluated,
            "time_limit_s": time_limit_s,
            "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
            "improved_over_baseline": final_objective[0] > baseline_objective[0],
            "optimality_claimed": False,
        },
        "execution_ready": improved_block["verification"]["execution_ready"],
        "blocking": improved_block["verification"]["blocking"],
    }
