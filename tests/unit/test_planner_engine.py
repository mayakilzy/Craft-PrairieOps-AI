"""P04 planner engine unit tests (ENGINES §3, acceptance T01–T07
semantics at the pure-module level).

The reference fixture stays immutable; every variant is derived from it
through the same normalization the API uses. The independent verifier is
exercised with deliberately corrupted schedules, and the improvement
engine must actually beat the greedy baseline on a constructed case.
"""

import json
import random
from pathlib import Path

import pytest

from api.app.modules.planner import snapshot as ps
from api.app.modules.planner.engine import solve
from api.app.modules.planner.verifier import verify

FIXTURE = json.loads(
    (
        Path(__file__).resolve().parents[2] / "master-plan" / "fixtures" / "planner_case.json"
    ).read_text()
)


def fixture_case(variant_id: str | None = None) -> dict:
    """The immutable fixture, optionally with one variant's changes applied
    (outage / contractor), through the same shape the API accepts."""
    body = json.loads(json.dumps(FIXTURE))
    if variant_id:
        variant = next(v for v in FIXTURE["variants"] if v["id"] == variant_id)
        changes = variant["changes"]
        if changes.get("C1_unavailable_slots"):
            body["disruptions"] = [
                {
                    "resource_type": "MACHINE",
                    "ref": "C1",
                    "slots": changes["C1_unavailable_slots"],
                    "cause": "outage",
                }
            ]
        if changes.get("additional_machine"):
            body["machines"] = body["machines"] + [changes["additional_machine"]]
        if changes.get("additional_operator"):
            body["operators"] = body["operators"] + [changes["additional_operator"]]
    return body


def _run(variant_id: str | None = None, **solve_kwargs):
    snap = ps.normalize_case(fixture_case(variant_id))
    return snap, solve(snap, **solve_kwargs)


# ------------------------------------------------------- snapshot validation


class TestSnapshotValidation:
    def test_negative_rate_rejected(self):
        case = fixture_case()
        case["machines"][0]["rate_ac_per_h"] = -5
        with pytest.raises(ps.SnapshotInvalid, match="rate_ac_per_h"):
            ps.normalize_case(case)

    def test_nan_area_rejected(self):
        case = fixture_case()
        case["tasks"][0]["remaining_area_ac"] = float("nan")
        with pytest.raises(ps.SnapshotInvalid, match="finite"):
            ps.normalize_case(case)

    def test_slot_out_of_range_rejected(self):
        case = fixture_case()
        case["tasks"][0]["eligible_slots"] = [0, 4]
        with pytest.raises(ps.SnapshotInvalid, match="outside the horizon"):
            ps.normalize_case(case)

    def test_duplicate_task_id_rejected(self):
        case = fixture_case()
        case["tasks"][1]["id"] = "F1"
        with pytest.raises(ps.SnapshotInvalid, match="duplicate task"):
            ps.normalize_case(case)

    def test_no_tasks_rejected(self):
        case = fixture_case()
        case["tasks"] = []
        with pytest.raises(ps.SnapshotInvalid, match="at least one task"):
            ps.normalize_case(case)

    def test_unknown_disruption_resource_rejected(self):
        case = fixture_case()
        case["disruptions"] = [{"resource_type": "MACHINE", "ref": "NOPE", "slots": [1]}]
        with pytest.raises(ps.SnapshotInvalid, match="unknown machine"):
            ps.normalize_case(case)

    def test_travel_geq_slot_rejected(self):
        case = fixture_case()
        case["constraints"] = {"travel_setup_minutes": 60}
        with pytest.raises(ps.SnapshotInvalid, match="positive productive time"):
            ps.normalize_case(case)

    def test_missing_constraints_fail_closed_as_unknowns(self):
        snap = ps.normalize_case(fixture_case())
        # travel 0 is explicitly declared by the fixture; the rest unknown.
        assert snap["travel_setup_minutes"] == 0.0
        assert "STORAGE_UNMODELED" in snap["unknowns"]
        assert "YIELD_UNMODELED" in snap["unknowns"]
        assert "HAUL_UNMODELED" in snap["unknowns"]

    def test_priority_must_be_positive(self):
        case = fixture_case()
        case["tasks"][0]["priority"] = 0
        with pytest.raises(ps.SnapshotInvalid, match="priority"):
            ps.normalize_case(case)


# ------------------------------------------------------- fixture T01–T03


class TestReferenceFixture:
    def test_t01_baseline_completes_160_acres(self):
        snap, out = _run("BASELINE")
        expected = next(v for v in FIXTURE["variants"] if v["id"] == "BASELINE")["expected"]
        assert out["status"] == "OK"
        assert out["totals"]["fulfilled_ac"] == expected["fulfilled_ac"]
        assert out["totals"]["unmet_ac"] == expected["unmet_ac"]
        assert out["totals"]["by_task_ac"] == expected["by_task_ac"]
        # each slot at most machine capacity (40 ac in one hour)
        per_slot = {}
        for a in out["assignments"]:
            per_slot[a["slot"]] = per_slot.get(a["slot"], 0) + a["area_ac"]
        assert all(v <= 40.0 for v in per_slot.values())
        assert out["verification"]["verified"] is True
        assert out["solver"]["optimality_claimed"] is False

    def test_t02_outage_80_fulfilled_no_work_in_outage(self):
        snap, out = _run("OUTAGE")
        expected = next(v for v in FIXTURE["variants"] if v["id"] == "OUTAGE")["expected"]
        assert out["status"] == "PARTIAL"
        assert out["totals"]["fulfilled_ac"] == expected["fulfilled_ac"]
        assert out["totals"]["unmet_ac"] == expected["unmet_ac"]
        assert out["totals"]["by_task_ac"] == expected["by_task_ac"]
        outage_slots = {1, 2}
        assert not [a for a in out["assignments"] if a["slot"] in outage_slots]
        assert out["verification"]["verified"] is True

    def test_t03_contractor_restores_160_without_duplicates(self):
        snap, out = _run("CONTRACTOR")
        expected = next(v for v in FIXTURE["variants"] if v["id"] == "CONTRACTOR")["expected"]
        assert out["status"] == "OK"
        assert out["totals"]["fulfilled_ac"] == expected["fulfilled_ac"]
        assert out["totals"]["by_task_ac"] == expected["by_task_ac"]
        # no duplicate machine/operator/field-slot bookings (verifier)
        assert out["verification"]["verified"] is True
        machines_used = [(a["machine_id"], a["slot"]) for a in out["assignments"]]
        operators_used = [(a["operator_id"], a["slot"]) for a in out["assignments"]]
        field_slots = [(a["task_id"], a["slot"]) for a in out["assignments"]]
        assert len(machines_used) == len(set(machines_used))
        assert len(operators_used) == len(set(operators_used))
        assert len(field_slots) == len(set(field_slots))

    def test_improvement_actually_beats_greedy_on_constructed_case(self):
        case = {
            "horizon_start": "2027-09-15T14:00:00Z",
            "slot_minutes": 60,
            "slot_count": 3,
            "tasks": [
                {"id": "A", "remaining_area_ac": 80, "eligible_slots": [0, 1, 2], "priority": 2},
                {"id": "B", "remaining_area_ac": 40, "eligible_slots": [1], "priority": 1},
            ],
            "machines": [
                {
                    "id": "C1",
                    "capabilities": ["HARVEST"],
                    "rate_ac_per_h": 40,
                    "available_slots": [0, 1, 2],
                }
            ],
            "operators": [
                {
                    "id": "O1",
                    "capabilities": ["HARVEST"],
                    "available_slots": [0, 1, 2],
                    "max_scheduled_hours": 4,
                }
            ],
        }
        snap = ps.normalize_case(case)
        out = solve(snap, time_limit_s=5.0)
        # greedy strands B (earliest-slot myopia); the search shifts A's
        # slot-1 work to slot 2 and fills B into slot 1.
        assert out["baseline"]["totals"]["fulfilled_ac"] == 80.0
        assert out["totals"]["fulfilled_ac"] == 120.0
        assert out["solver"]["improved_over_baseline"] is True
        assert out["verification"]["verified"] is True


# ------------------------------------------------- independent verifier


class TestVerifierRejectsCorruption:
    def _valid(self):
        snap = ps.normalize_case(fixture_case("BASELINE"))
        out = solve(snap, time_limit_s=2.0)
        return snap, out["assignments"]

    def test_valid_schedule_passes(self):
        snap, assignments = self._valid()
        report = verify(snap, assignments)
        assert report["verified"] is True

    def test_duplicate_machine_booking_rejected(self):
        snap, assignments = self._valid()
        a = dict(assignments[0])
        a["task_id"] = [x for x in snap["tasks"] if x["id"] != a["task_id"]][0]["id"]
        a["area_ac"] = 10.0
        corrupted = assignments + [a]
        report = verify(snap, corrupted)
        assert report["verified"] is False
        assert any(v["code"] == "MACHINE_DOUBLE_BOOKED" for v in report["violations"])

    def test_area_over_remaining_rejected(self):
        snap, assignments = self._valid()
        corrupted = [dict(a) for a in assignments]
        corrupted[0]["area_ac"] = 80.0  # over the per-slot machine capacity
        report = verify(snap, corrupted)
        assert any(v["code"] == "MACHINE_CAPACITY_EXCEEDED" for v in report["violations"])

    def test_negative_area_rejected(self):
        snap, assignments = self._valid()
        corrupted = [dict(a) for a in assignments]
        corrupted[0]["area_ac"] = -5.0
        report = verify(snap, corrupted)
        assert any(v["code"] == "NONPOSITIVE_AREA" for v in report["violations"])

    def test_slot_out_of_range_rejected(self):
        snap, assignments = self._valid()
        corrupted = [dict(a) for a in assignments]
        corrupted[0]["slot"] = 99
        report = verify(snap, corrupted)
        assert any(v["code"] == "SLOT_OUT_OF_HORIZON" for v in report["violations"])

    def test_ineligible_slot_rejected(self):
        snap, assignments = self._valid()
        # F1 is eligible only in slots 0–1; move one assignment to slot 3.
        corrupted = [dict(a) for a in assignments]
        f1 = next(a for a in corrupted if a["task_id"] == "F1")
        f1["slot"] = 3
        report = verify(snap, corrupted)
        assert any(v["code"] == "TASK_NOT_ELIGIBLE_IN_SLOT" for v in report["violations"])

    def test_capability_mismatch_rejected(self):
        snap, assignments = self._valid()
        snap["tasks"][0]["required_capability"] = "SPRAY"
        report = verify(snap, assignments)
        assert any(v["code"] == "MACHINE_NOT_CAPABLE" for v in report["violations"])

    def test_disruption_violation_rejected(self):
        snap, assignments = self._valid()
        snap["disruptions"] = [
            {"resource_type": "MACHINE", "ref": "C1", "slots": [0, 1, 2, 3], "cause": "x"}
        ]
        report = verify(snap, assignments)
        assert any(v["code"] == "DISRUPTION_VIOLATION" for v in report["violations"])

    def test_two_machines_same_field_slot_rejected(self):
        snap, assignments = self._valid()
        a = dict(assignments[0])
        a["machine_id"] = "C2"
        snap["machines"].append(
            {
                "id": "C2",
                "capabilities": ["HARVEST"],
                "rate_ac_per_h": 40,
                "available_slots": [0, 1, 2, 3],
            }
        )
        report = verify(snap, assignments + [a])
        assert any(v["code"] == "FIELD_SLOT_DOUBLE_MACHINE" for v in report["violations"])

    def test_operator_hours_rejected(self):
        snap = ps.normalize_case(
            {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": 4,
                "tasks": [{"id": "F1", "remaining_area_ac": 160, "eligible_slots": [0, 1, 2, 3]}],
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
                        "max_scheduled_hours": 2,
                    }
                ],
            }
        )
        out = solve(snap, time_limit_s=2.0)
        # The engine respects the limit: only 80 ac fit in two hours.
        assert out["totals"]["fulfilled_ac"] == 80.0
        assert out["verification"]["verified"] is True
        # A corrupted schedule ignoring the limit is rejected.
        corrupted = []
        for slot in range(4):
            corrupted.append(
                {
                    "task_id": "F1",
                    "field_ref": "F1",
                    "slot": slot,
                    "slot_start": "2027-09-15T14:00:00+00:00",
                    "slot_end": "2027-09-15T15:00:00+00:00",
                    "machine_id": "C1",
                    "operator_id": "O1",
                    "area_ac": 40.0,
                }
            )
        report = verify(snap, corrupted)
        assert any(v["code"] == "OPERATOR_HOURS_EXCEEDED" for v in report["violations"])

    def test_storage_tonnes_overrun_rejected(self):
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
        # Capacity would allow 80 ac (160 t) but storage caps at 100 t → 50 ac.
        assert out["totals"]["fulfilled_ac"] == 50.0
        assert out["verification"]["verified"] is True
        corrupted = [
            {
                "task_id": "F1",
                "field_ref": "F1",
                "slot": 0,
                "slot_start": "2027-09-15T14:00:00+00:00",
                "slot_end": "2027-09-15T15:00:00+00:00",
                "machine_id": "C1",
                "operator_id": "O1",
                "area_ac": 40.0,
            },
            {
                "task_id": "F1",
                "field_ref": "F1",
                "slot": 1,
                "slot_start": "2027-09-15T15:00:00+00:00",
                "slot_end": "2027-09-15T16:00:00+00:00",
                "machine_id": "C1",
                "operator_id": "O1",
                "area_ac": 40.0,
            },
        ]
        report = verify(snap, corrupted)
        assert any(v["code"] == "STORAGE_TONNES_EXCEEDED" for v in report["violations"])

    def test_haul_per_slot_overrun_rejected(self):
        snap = ps.normalize_case(
            {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": 2,
                "constraints": {"yield_t_per_ac": 2.0, "haul_capacity_tonnes_per_slot": 40},
                "tasks": [{"id": "F1", "remaining_area_ac": 80, "eligible_slots": [0, 1]}],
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
        # 40 t per slot = 20 ac per slot → 40 ac total.
        assert out["totals"]["fulfilled_ac"] == 40.0
        corrupted = [
            {
                "task_id": "F1",
                "field_ref": "F1",
                "slot": 0,
                "slot_start": "2027-09-15T14:00:00+00:00",
                "slot_end": "2027-09-15T15:00:00+00:00",
                "machine_id": "C1",
                "operator_id": "O1",
                "area_ac": 40.0,
            }
        ]
        report = verify(snap, corrupted)
        assert any(v["code"] == "HAUL_TONNES_EXCEEDED" for v in report["violations"])

    def test_unknowns_block_execution_ready(self):
        snap = ps.normalize_case(fixture_case())
        out = solve(snap, time_limit_s=2.0)
        assert out["verification"]["verified"] is True
        assert out["execution_ready"] is False
        assert "STORAGE_UNMODELED" in out["blocking"]

    def test_unknown_task_reference_rejected(self):
        snap, assignments = self._valid()
        corrupted = [dict(a) for a in assignments]
        corrupted[0]["task_id"] = "GHOST"
        report = verify(snap, corrupted)
        assert any(v["code"] == "TASK_UNKNOWN_REF" for v in report["violations"])


# ------------------------------------------------ determinism and limits


class TestDeterminismAndLimits:
    def test_same_input_same_output(self):
        case = fixture_case("CONTRACTOR")
        snap1 = ps.normalize_case(case)
        snap2 = ps.normalize_case(case)
        out1 = solve(snap1, time_limit_s=5.0)
        out2 = solve(snap2, time_limit_s=5.0)

        def sig(out):
            return [
                (a["task_id"], a["slot"], a["machine_id"], a["operator_id"], a["area_ac"])
                for a in out["assignments"]
            ]

        assert sig(out1) == sig(out2)

    def test_timeout_is_honest_and_result_verified(self):
        case = fixture_case("BASELINE")
        snap = ps.normalize_case(case)
        out = solve(snap, time_limit_s=0.05, max_iterations=100000)
        assert out["solver"]["status"] in ("CONVERGED", "TIMEOUT", "ITERATION_LIMIT")
        assert out["verification"]["verified"] is True
        assert out["solver"]["optimality_claimed"] is False

    def test_randomized_small_instances_hold_hard_constraints(self):
        rng = random.Random(20240915)
        for case_index in range(25):
            slot_count = rng.randint(2, 6)
            machines = [
                {
                    "id": f"M{i}",
                    "capabilities": ["HARVEST"],
                    "rate_ac_per_h": rng.choice([20, 30, 40]),
                    "available_slots": [s for s in range(slot_count) if rng.random() > 0.2],
                }
                for i in range(rng.randint(1, 2))
            ]
            operators = [
                {
                    "id": f"O{i}",
                    "capabilities": ["HARVEST"],
                    "available_slots": [s for s in range(slot_count) if rng.random() > 0.2],
                    "max_scheduled_hours": rng.randint(2, 6),
                }
                for i in range(rng.randint(1, 2))
            ]
            tasks = [
                {
                    "id": f"T{i}",
                    "remaining_area_ac": rng.choice([20, 40, 60, 80]),
                    "eligible_slots": [s for s in range(slot_count) if rng.random() > 0.3],
                    "priority": rng.randint(1, 2),
                }
                for i in range(rng.randint(1, 3))
            ]
            case = {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": slot_count,
                "tasks": tasks,
                "machines": machines,
                "operators": operators,
            }
            if not machines or not operators:
                continue
            snap = ps.normalize_case(case)
            out = solve(snap, time_limit_s=2.0)
            assert out["verification"]["verified"] is True, case_index
            assert out["status"] in ("OK", "PARTIAL", "NO_FEASIBLE_PLAN")
            # determinism on repeat
            out2 = solve(ps.normalize_case(case), time_limit_s=2.0)
            assert out["assignments"] == out2["assignments"], case_index
            # no over-assignment
            for t in snap["tasks"]:
                assigned = sum(a["area_ac"] for a in out["assignments"] if a["task_id"] == t["id"])
                assert assigned <= t["remaining_area_ac"] + 1e-9


# ------------------------------------------------------- honest reasons


class TestUnmetReasonsAndSoftCost:
    def test_no_window_means_no_eligible_window_reason(self):
        case = fixture_case()
        case["tasks"][0]["eligible_slots"] = []
        snap = ps.normalize_case(case)
        out = solve(snap, time_limit_s=2.0)
        f1 = next(u for u in out["unmet"] if u["task_id"] == "F1")
        assert "NO_ELIGIBLE_WINDOW" in f1["reasons"]

    def test_unreadiness_blocks_scheduling(self):
        case = fixture_case()
        case["tasks"][0]["readiness"] = "NOT_READY"
        snap = ps.normalize_case(case)
        out = solve(snap, time_limit_s=2.0)
        f1 = next(u for u in out["unmet"] if u["task_id"] == "F1")
        assert "READINESS_NOT_CONFIRMED" in f1["reasons"]
        assert not [a for a in out["assignments"] if a["task_id"] == "F1"]

    def test_capability_mismatch_names_the_blocking_constraint(self):
        case = fixture_case()
        case["tasks"][0]["required_capability"] = "SPRAY"
        snap = ps.normalize_case(case)
        out = solve(snap, time_limit_s=2.0)
        f1 = next(u for u in out["unmet"] if u["task_id"] == "F1")
        # Review-01 Task 5: the structured reason names the actually
        # identified blocking constraint, not a generic fallback.
        assert "NO_CAPABLE_MACHINE" in f1["reasons"]

    def test_travel_setup_reduces_capacity(self):
        case = {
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
                # enough operator hours for setup-inclusive slots
                {
                    "id": "O1",
                    "capabilities": ["HARVEST"],
                    "available_slots": [0, 1, 2, 3],
                    "max_scheduled_hours": 8,
                }
            ],
        }
        snap = ps.normalize_case(case)
        out = solve(snap, time_limit_s=2.0)
        # 30 productive minutes → 20 ac per slot; 4 slots → 80 ac total.
        assert out["totals"]["fulfilled_ac"] == 80.0
        assert all(a["area_ac"] <= 20.0 for a in out["assignments"])

    def test_supplied_costs_reported_and_acreage_dominates(self):
        case = fixture_case()
        case["costs"] = {"machine_hourly_cost": 10.0, "operator_hourly_cost": 5.0}
        snap = ps.normalize_case(case)
        out = solve(snap, time_limit_s=2.0)
        assert out["objective"]["soft_cost"] == 4 * 15.0
        # tier 1 (weighted acreage) is maximized first: still 160 ac.
        assert out["totals"]["fulfilled_ac"] == 160.0
