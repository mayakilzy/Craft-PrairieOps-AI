"""P04 acceptance engine checks (T05/T06 unit-level evidence).

Runs the REAL planner engine and independent verifier on constructed
cases: corrupted-schedule rejection, honest timeout behavior,
determinism on repeated inputs and randomized small instances. Prints
one PASS/FAIL line per check; exits non-zero on any failure. Invoked by
scripts/acceptance_p04.sh (the live-server scenarios live there).
"""

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.app.modules.planner import snapshot as ps
from api.app.modules.planner.engine import solve
from api.app.modules.planner.verifier import verify

_FAILURES: list[str] = []
FIXTURE = json.loads(
    (
        Path(__file__).resolve().parents[1] / "master-plan" / "fixtures" / "planner_case.json"
    ).read_text()
)


def check(label: str, ok: bool) -> None:
    print(("PASS: " if ok else "FAIL: ") + label)
    if not ok:
        _FAILURES.append(label)


def base_case() -> dict:
    return json.loads(json.dumps(FIXTURE))


# --- T05: constructed overruns rejected by the independent verifier ----
snap = ps.normalize_case(
    {
        "horizon_start": "2027-09-15T14:00:00Z",
        "slot_minutes": 60,
        "slot_count": 4,
        "constraints": {"yield_t_per_ac": 2.0, "storage_capacity_tonnes": 100},
        "tasks": [{"id": "F1", "remaining_area_ac": 160, "eligible_slots": [0, 1]}],
        "machines": [
            {
                "id": "C1",
                "capabilities": ["HARVEST"],
                "rate_ac_per_h": 40,
                "available_slots": [0, 1],
            }
        ],
        "operators": [
            {
                "id": "O1",
                "capabilities": ["HARVEST"],
                "available_slots": [0, 1],
                "max_scheduled_hours": 4,
            }
        ],
    }
)
out = solve(snap, time_limit_s=2.0)
check(
    "T05 storage-capped feasible plan (50 ac of 80 capacity)", out["totals"]["fulfilled_ac"] == 50.0
)
check("T05 storage-capped plan independently verified", out["verification"]["verified"])
corrupted = [
    {
        "task_id": "F1",
        "field_ref": "F1",
        "slot": s,
        "slot_start": "2027-09-15T14:00:00+00:00",
        "slot_end": "2027-09-15T15:00:00+00:00",
        "machine_id": "C1",
        "operator_id": "O1",
        "area_ac": 40.0,
    }
    for s in (0, 1)
]
report = verify(snap, corrupted)
check(
    "T05 constructed storage overrun rejected by verifier",
    any(v["code"] == "STORAGE_TONNES_EXCEEDED" for v in report["violations"]),
)

snap_travel = ps.normalize_case(
    {
        "horizon_start": "2027-09-15T14:00:00Z",
        "slot_minutes": 60,
        "slot_count": 4,
        "constraints": {"travel_setup_minutes": 30},
        "tasks": [{"id": "F1", "remaining_area_ac": 80, "eligible_slots": [0, 1, 2, 3]}],
        "machines": [
            {
                "id": "C1",
                "capabilities": ["HARVEST"],
                "rate_ac_per_h": 40,
                "available_slots": [0, 1, 2, 3],
            }
        ],
        "operators": [
            {
                "id": "O1",
                "capabilities": ["HARVEST"],
                "available_slots": [0, 1, 2, 3],
                "max_scheduled_hours": 8,
            }
        ],
    }
)
out_travel = solve(snap_travel, time_limit_s=2.0)
check(
    "T05 travel/setup reduces per-slot capacity (80 ac at 20 ac/slot)",
    out_travel["totals"]["fulfilled_ac"] == 80.0
    and all(a["area_ac"] <= 20.0 for a in out_travel["assignments"]),
)

# --- T06: corrupted schedules rejected; honest limits; determinism ----
snap_ok = ps.normalize_case(base_case())
valid = solve(snap_ok, time_limit_s=2.0)


def corrupt_and_check(label: str, mutate) -> None:
    corrupted = [dict(a) for a in valid["assignments"]]
    mutate(corrupted)
    report = verify(snap_ok, corrupted)
    check(label, report["verified"] is False)


corrupt_and_check(
    "T06 duplicate machine booking rejected",
    lambda a: a.append({**a[0], "task_id": "F2", "area_ac": 10.0}),
)
corrupt_and_check(
    "T06 negative area rejected", lambda a: a.__setitem__(0, {**a[0], "area_ac": -5.0})
)
corrupt_and_check(
    "T06 slot outside horizon rejected", lambda a: a.__setitem__(0, {**a[0], "slot": 99})
)
corrupt_and_check(
    "T06 double machine per field-slot rejected",
    lambda a: (
        a[0].__setitem__("task_id", "F2"),
        a[0].__setitem__("machine_id", "C1"),
    ),
)
check("T06 valid schedule accepted by verifier", valid["verification"]["verified"])

out_fast = solve(snap_ok, time_limit_s=0.05, max_iterations=100000)
check(
    "T06 honest solver status with tiny budget",
    out_fast["solver"]["status"] in ("CONVERGED", "TIMEOUT", "ITERATION_LIMIT")
    and out_fast["verification"]["verified"],
)
check("T06 no optimality claim ever made", valid["solver"]["optimality_claimed"] is False)

out_repeat = solve(ps.normalize_case(base_case()), time_limit_s=2.0)
sig = lambda o: [  # noqa: E731
    (a["task_id"], a["slot"], a["machine_id"], a["operator_id"], a["area_ac"])
    for a in o["assignments"]
]
check("T06 deterministic on repeated identical input", sig(valid) == sig(out_repeat))

rng = random.Random(20240915)
random_ok = True
for _ in range(25):
    slot_count = rng.randint(2, 6)
    case = {
        "horizon_start": "2027-09-15T14:00:00Z",
        "slot_minutes": 60,
        "slot_count": slot_count,
        "tasks": [
            {
                "id": f"T{i}",
                "remaining_area_ac": rng.choice([20, 40, 60, 80]),
                "eligible_slots": [s for s in range(slot_count) if rng.random() > 0.3],
                "priority": rng.randint(1, 2),
            }
            for i in range(rng.randint(1, 3))
        ],
        "machines": [
            {
                "id": f"M{i}",
                "capabilities": ["HARVEST"],
                "rate_ac_per_h": rng.choice([20, 30, 40]),
                "available_slots": [s for s in range(slot_count) if rng.random() > 0.2],
            }
            for i in range(rng.randint(1, 2))
        ],
        "operators": [
            {
                "id": f"O{i}",
                "capabilities": ["HARVEST"],
                "available_slots": [s for s in range(slot_count) if rng.random() > 0.2],
                "max_scheduled_hours": rng.randint(2, 6),
            }
            for i in range(rng.randint(1, 2))
        ],
    }
    if not case["machines"] or not case["operators"]:
        continue
    result = solve(ps.normalize_case(case), time_limit_s=2.0)
    if not result["verification"]["verified"]:
        random_ok = False
        break
check("T06 25 randomized small instances hold all hard constraints", random_ok)

sys.exit(1 if _FAILURES else 0)
