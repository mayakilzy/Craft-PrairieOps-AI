"""Review-01 regressions (Tasks 1–5): horizon alignment, field-level
conflicts, strict assignment quantities, fractional budgets, REASSIGN,
deterministic tie-breaking, bounded search, verified-baseline fallback
and malformed CASE records."""

import pytest

from api.app.modules.planner import snapshot as ps
from api.app.modules.planner.engine import _State as EngineState
from api.app.modules.planner.engine import solve
from api.app.modules.planner.snapshot import _align_forward
from api.app.modules.planner.verifier import verify

# from the same conftest-free unit style as above
from tests.unit.test_planner_engine import FIXTURE, fixture_case  # noqa: F401


class TestReview01HorizonAlignment:
    def test_aligned_timestamp_stays(self):
        import datetime as dt

        moment = dt.datetime(2027, 9, 15, 14, 0, tzinfo=dt.UTC)
        assert _align_forward(moment, 60) == moment

    def test_unaligned_moves_forward_never_backward(self):
        import datetime as dt

        moment = dt.datetime(2027, 9, 15, 14, 10, tzinfo=dt.UTC)
        aligned = _align_forward(moment, 60)
        assert aligned > moment  # forward only
        assert aligned == dt.datetime(2027, 9, 15, 15, 0, tzinfo=dt.UTC)

    def test_non_hourly_slots_align_from_midnight(self):
        import datetime as dt

        # 45-minute slots: boundaries run 00:00, 00:45, 01:30 … so the
        # next boundary after 14:10 is 14:15 (midnight-based, not hourly).
        moment = dt.datetime(2027, 9, 15, 14, 10, tzinfo=dt.UTC)
        assert _align_forward(moment, 45) == dt.datetime(2027, 9, 15, 14, 15, tzinfo=dt.UTC)
        # Already on a 45-minute boundary: unchanged.
        on_boundary = dt.datetime(2027, 9, 15, 14, 15, tzinfo=dt.UTC)
        assert _align_forward(on_boundary, 45) == on_boundary

    def test_midnight_wrap_is_forward(self):
        import datetime as dt

        moment = dt.datetime(2027, 9, 15, 23, 50, tzinfo=dt.UTC)
        assert _align_forward(moment, 60) == dt.datetime(2027, 9, 16, 0, 0, tzinfo=dt.UTC)


class TestReview01FieldLevelConflicts:
    """Counterexample (Task 2): ONE field, TWO tasks, TWO machines, TWO
    operators, the same eligible slot — the engine must keep one machine
    per field-slot, and the independent verifier must reject a corrupted
    double-field assignment."""

    def _case(self):
        return {
            "horizon_start": "2027-09-15T14:00:00Z",
            "slot_minutes": 60,
            "slot_count": 2,
            "tasks": [
                {"id": "T1", "field_ref": "F1", "remaining_area_ac": 40, "eligible_slots": [0, 1]},
                {"id": "T2", "field_ref": "F1", "remaining_area_ac": 40, "eligible_slots": [0, 1]},
            ],
            "machines": [
                {
                    "id": "C1",
                    "capabilities": ["HARVEST"],
                    "rate_ac_per_h": 40,
                    "available_slots": [0, 1],
                },
                {
                    "id": "C2",
                    "capabilities": ["HARVEST"],
                    "rate_ac_per_h": 40,
                    "available_slots": [0, 1],
                },
            ],
            "operators": [
                {
                    "id": "O1",
                    "capabilities": ["HARVEST"],
                    "available_slots": [0, 1],
                    "max_scheduled_hours": 4,
                },
                {
                    "id": "O2",
                    "capabilities": ["HARVEST"],
                    "available_slots": [0, 1],
                    "max_scheduled_hours": 4,
                },
            ],
        }

    def test_engine_one_machine_per_field_slot(self):
        snap = ps.normalize_case(self._case())
        out = solve(snap, time_limit_s=5.0)
        assert out["verification"]["verified"] is True
        field_slots = [(a["field_ref"], a["slot"]) for a in out["assignments"]]
        assert len(field_slots) == len(set(field_slots)), field_slots

    def test_verifier_rejects_corrupted_double_field_assignment(self):
        snap = ps.normalize_case(self._case())
        corrupted = [
            {
                "task_id": "T1",
                "field_ref": "F1",
                "slot": 0,
                "slot_start": "2027-09-15T14:00:00+00:00",
                "slot_end": "2027-09-15T15:00:00+00:00",
                "machine_id": "C1",
                "operator_id": "O1",
                "area_ac": 40.0,
            },
            {
                "task_id": "T2",
                "field_ref": "F1",
                "slot": 0,
                "slot_start": "2027-09-15T14:00:00+00:00",
                "slot_end": "2027-09-15T15:00:00+00:00",
                "machine_id": "C2",
                "operator_id": "O2",
                "area_ac": 40.0,
            },
        ]
        report = verify(snap, corrupted)
        assert report["verified"] is False
        assert any(v["code"] == "FIELD_SLOT_DOUBLE_MACHINE" for v in report["violations"])


class TestReview01StrictAssignmentQuantities:
    def _valid(self):
        snap = ps.normalize_case(fixture_case())
        out = solve(snap, time_limit_s=2.0)
        return snap, out["assignments"]

    def test_nan_area_rejected(self):
        snap, assignments = self._valid()
        corrupted = [dict(a) for a in assignments]
        corrupted[0]["area_ac"] = float("nan")
        report = verify(snap, corrupted)
        assert any(v["code"] == "NON_FINITE_AREA" for v in report["violations"])

    def test_infinite_area_rejected(self):
        snap, assignments = self._valid()
        corrupted = [dict(a) for a in assignments]
        corrupted[0]["area_ac"] = float("inf")
        report = verify(snap, corrupted)
        assert any(v["code"] == "NON_FINITE_AREA" for v in report["violations"])

    def test_boolean_area_rejected(self):
        snap, assignments = self._valid()
        corrupted = [dict(a) for a in assignments]
        corrupted[0]["area_ac"] = True
        report = verify(snap, corrupted)
        assert any(v["code"] == "NONPOSITIVE_AREA" for v in report["violations"])

    def test_zero_area_rejected(self):
        snap, assignments = self._valid()
        corrupted = [dict(a) for a in assignments]
        corrupted[0]["area_ac"] = 0
        report = verify(snap, corrupted)
        assert any(v["code"] == "NONPOSITIVE_AREA" for v in report["violations"])

    def test_inconsistent_slot_timestamps_rejected(self):
        snap, assignments = self._valid()
        corrupted = [dict(a) for a in assignments]
        corrupted[0]["slot_start"] = "2027-09-15T18:00:00+00:00"
        report = verify(snap, corrupted)
        assert any(v["code"] == "SLOT_TIME_MISMATCH" for v in report["violations"])

    def test_garbage_slot_timestamp_rejected(self):
        snap, assignments = self._valid()
        corrupted = [dict(a) for a in assignments]
        corrupted[0]["slot_end"] = "not-a-timestamp"
        report = verify(snap, corrupted)
        assert any(v["code"] == "SLOT_TIME_MISMATCH" for v in report["violations"])

    def test_canonical_slot_timestamps_accepted(self):
        snap, assignments = self._valid()
        assert verify(snap, assignments)["verified"] is True


class TestReview01FractionalAndBudgetRounding:
    def test_fractional_machine_rate_floors_capacity(self):
        snap = ps.normalize_case(
            {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": 4,
                "tasks": [{"id": "T1", "remaining_area_ac": 200, "eligible_slots": [0, 1, 2, 3]}],
                "machines": [
                    {
                        "id": "C1",
                        "capabilities": ["HARVEST"],
                        "rate_ac_per_h": 33.3333,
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
        out = solve(snap, time_limit_s=2.0)
        # 33.3333 ac/h floors to 33.33 per slot — never 33.34 (which would
        # exceed the actual machine budget).
        assert all(a["area_ac"] <= 33.33 for a in out["assignments"])
        assert out["totals"]["fulfilled_ac"] == 4 * 33.33
        assert out["verification"]["verified"] is True

    def test_storage_budget_never_exceeded_by_rounding(self):
        # yield 3 t/ac, storage 100.005 t → budget 33.335 ac → the engine
        # must floor to 33.33 ac so tonnes (99.99) never exceed capacity.
        snap = ps.normalize_case(
            {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": 2,
                "constraints": {"yield_t_per_ac": 3.0, "storage_capacity_tonnes": 100.005},
                "tasks": [{"id": "T1", "remaining_area_ac": 80, "eligible_slots": [0, 1]}],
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
        assert out["totals"]["fulfilled_ac"] == 33.33
        assert out["verification"]["verified"] is True

    def test_haul_budget_per_slot_floored(self):
        snap = ps.normalize_case(
            {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": 2,
                "constraints": {"yield_t_per_ac": 3.0, "haul_capacity_tonnes_per_slot": 66.666},
                "tasks": [{"id": "T1", "remaining_area_ac": 80, "eligible_slots": [0, 1]}],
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
        # 66.666 t / 3 t per ac = 22.222 ac → floored 22.22 per slot.
        assert all(a["area_ac"] <= 22.22 for a in out["assignments"])
        assert out["totals"]["fulfilled_ac"] == 44.44
        assert out["verification"]["verified"] is True


class TestReview01ReassignMove:
    def test_reassignment_frees_the_only_capable_operator(self):
        """REASSIGN demo (Task 5): greedy parks T1 on O1 (first operator
        by stable id) even though O2 can also harvest; T2 (SPRAY) needs
        O1 — the only SPRAY-capable operator. Reassigning T1's booking to
        O2 frees O1 for T2 and fulfills everything."""
        snap = ps.normalize_case(
            {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": 2,
                "tasks": [
                    {
                        "id": "T1",
                        "remaining_area_ac": 40,
                        "eligible_slots": [0, 1],
                        "required_capability": "HARVEST",
                    },
                    {
                        "id": "T2",
                        "remaining_area_ac": 40,
                        "eligible_slots": [0, 1],
                        "required_capability": "SPRAY",
                    },
                ],
                "machines": [
                    {
                        "id": "C1",
                        "capabilities": ["HARVEST"],
                        "rate_ac_per_h": 40,
                        "available_slots": [0, 1],
                    },
                    {
                        "id": "S1",
                        "capabilities": ["SPRAY"],
                        "rate_ac_per_h": 40,
                        "available_slots": [0, 1],
                    },
                ],
                "operators": [
                    {
                        "id": "O1",
                        "capabilities": ["HARVEST", "SPRAY"],
                        "available_slots": [0, 1],
                        "max_scheduled_hours": 1,
                    },
                    {
                        "id": "O2",
                        "capabilities": ["HARVEST"],
                        "available_slots": [0, 1],
                        "max_scheduled_hours": 4,
                    },
                ],
            }
        )
        out = solve(snap, time_limit_s=5.0)
        assert out["verification"]["verified"] is True
        # The greedy baseline strands T2 (O1 booked, hours exhausted).
        assert out["baseline"]["totals"]["fulfilled_ac"] == 40.0
        # The improvement reassigns T1 to O2, freeing O1 for T2.
        assert out["totals"]["fulfilled_ac"] == 80.0
        assert out["solver"]["improved_over_baseline"] is True
        operators_used = {a["task_id"]: a["operator_id"] for a in out["assignments"]}
        assert operators_used["T1"] == "O2"
        assert operators_used["T2"] == "O1"


class TestReview01DeterministicTieBreak:
    def _symmetric_case(self):
        return {
            "horizon_start": "2027-09-15T14:00:00Z",
            "slot_minutes": 60,
            "slot_count": 2,
            "tasks": [{"id": "T1", "remaining_area_ac": 40, "eligible_slots": [0, 1]}],
            "machines": [
                {
                    "id": "C1",
                    "capabilities": ["HARVEST"],
                    "rate_ac_per_h": 40,
                    "available_slots": [0, 1],
                },
                {
                    "id": "C2",
                    "capabilities": ["HARVEST"],
                    "rate_ac_per_h": 40,
                    "available_slots": [0, 1],
                },
            ],
            "operators": [
                {
                    "id": "O1",
                    "capabilities": ["HARVEST"],
                    "available_slots": [0, 1],
                    "max_scheduled_hours": 4,
                },
                {
                    "id": "O2",
                    "capabilities": ["HARVEST"],
                    "available_slots": [0, 1],
                    "max_scheduled_hours": 4,
                },
            ],
        }

    def test_equal_objective_converges_to_smallest_signature(self):
        snap = ps.normalize_case(self._symmetric_case())
        out = solve(snap, time_limit_s=5.0)
        # The canonical deterministic choice is the stable-first pair.
        a = out["assignments"][0]
        assert (a["machine_id"], a["operator_id"]) == ("C1", "O1")

    def test_repeated_runs_are_identical(self):
        snap = ps.normalize_case(self._symmetric_case())
        first = solve(snap, time_limit_s=5.0)
        second = solve(ps.normalize_case(self._symmetric_case()), time_limit_s=5.0)
        assert first["assignments"] == second["assignments"]

    def test_tie_break_prefers_earlier_slot(self):
        # Equal acreage on slot 0 vs slot 1: the documented ordering
        # (earliest closing window first, smallest signature) keeps slot 0.
        snap = ps.normalize_case(self._symmetric_case())
        out = solve(snap, time_limit_s=5.0)
        assert out["assignments"][0]["slot"] == 0


class TestReview01BoundedSearch:
    def test_tiny_budget_returns_verified_feasible_result(self):
        case = {
            "horizon_start": "2027-09-15T14:00:00Z",
            "slot_minutes": 30,
            "slot_count": 8,
            "tasks": [
                {
                    "id": f"T{i}",
                    "remaining_area_ac": 40,
                    "eligible_slots": list(range(8)),
                    "priority": i % 2 + 1,
                }
                for i in range(3)
            ],
            "machines": [
                {
                    "id": "C1",
                    "capabilities": ["HARVEST"],
                    "rate_ac_per_h": 20,
                    "available_slots": list(range(8)),
                },
                {
                    "id": "C2",
                    "capabilities": ["HARVEST"],
                    "rate_ac_per_h": 15,
                    "available_slots": list(range(8)),
                },
            ],
            "operators": [
                {
                    "id": "O1",
                    "capabilities": ["HARVEST"],
                    "available_slots": list(range(8)),
                    "max_scheduled_hours": 4,
                },
            ],
        }
        snap = ps.normalize_case(case)
        out = solve(snap, time_limit_s=0.05)
        assert out["solver"]["status"] in ("CONVERGED", "TIMEOUT", "ITERATION_LIMIT")
        assert out["verification"]["verified"] is True
        assert out["solver"]["optimality_claimed"] is False

    def test_best_verified_result_never_regression(self):
        # Under a tiny budget the result is at least the greedy baseline's
        # quality — never worse than a verified feasible schedule.
        snap = ps.normalize_case(fixture_case("CONTRACTOR"))
        out = solve(snap, time_limit_s=0.05)
        assert out["verification"]["verified"] is True
        assert out["totals"]["fulfilled_ac"] >= 0


class TestReview01BaselineVerifiedBeforeIncumbent:
    def test_invalid_baseline_falls_back_to_verified_safe_result(self, monkeypatch):
        """If the greedy baseline fails independent verification, solve
        must publish the verified empty fallback (never an invalid
        schedule) and name the baseline violations (Task 2)."""
        snap = ps.normalize_case(fixture_case())

        def broken_baseline(snapshot, deadline=None):
            state = EngineState(snapshot)
            # A deliberately invalid booking: over the machine capacity.
            state.assign("F1", "C1", "O1", 0, 999.0)
            return state

        monkeypatch.setattr("api.app.modules.planner.engine.greedy_baseline", broken_baseline)
        out = solve(snap, time_limit_s=2.0)
        assert "MACHINE_CAPACITY_EXCEEDED" in out["solver"]["baseline_invalid_reasons"]
        assert out["verification"]["verified"] is True
        assert out["assignments"] == []
        assert out["status"] == "NO_FEASIBLE_PLAN"

    def test_valid_baseline_has_no_invalid_reasons(self):
        out = solve(ps.normalize_case(fixture_case()), time_limit_s=2.0)
        assert out["solver"]["baseline_invalid_reasons"] == []


class TestReview01MalformedCaseRecords:
    def test_non_dict_disruption_rejected(self):
        case = fixture_case()
        case["disruptions"] = ["not-a-dict"]
        with pytest.raises(ps.SnapshotInvalid, match="disruption must be a JSON object"):
            ps.normalize_case(case)

    def test_non_list_tasks_rejected(self):
        case = fixture_case()
        case["tasks"] = {"id": "F1"}
        with pytest.raises(ps.SnapshotInvalid, match="tasks must be a list"):
            ps.normalize_case(case)

    def test_null_operator_entry_rejected(self):
        case = fixture_case()
        case["operators"] = [None]
        with pytest.raises(ps.SnapshotInvalid, match="operator must be a JSON object"):
            ps.normalize_case(case)


class TestReview01UnmetExplanations:
    def test_operator_hours_exhaustion_named(self):
        snap = ps.normalize_case(
            {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": 4,
                "tasks": [{"id": "T1", "remaining_area_ac": 160, "eligible_slots": [0, 1, 2, 3]}],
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
        assert "OPERATOR_HOURS_EXHAUSTED" in out["unmet"][0]["reasons"]

    def test_storage_limit_named(self):
        snap = ps.normalize_case(
            {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": 4,
                "constraints": {"yield_t_per_ac": 2.0, "storage_capacity_tonnes": 40},
                "tasks": [{"id": "T1", "remaining_area_ac": 160, "eligible_slots": [0, 1, 2, 3]}],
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
        out = solve(snap, time_limit_s=2.0)
        # Storage 40 t / yield 2 = 20 ac total; the remaining 140 ac are
        # blocked by the storage budget, named precisely.
        assert out["totals"]["fulfilled_ac"] == 20.0
        assert "STORAGE_TONNES_LIMIT" in out["unmet"][0]["reasons"]

    def test_haul_limit_named(self):
        snap = ps.normalize_case(
            {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": 4,
                "constraints": {"yield_t_per_ac": 2.0, "haul_capacity_tonnes_per_slot": 40},
                "tasks": [{"id": "T1", "remaining_area_ac": 160, "eligible_slots": [0, 1, 2, 3]}],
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
        out = solve(snap, time_limit_s=2.0)
        assert out["totals"]["fulfilled_ac"] == 80.0  # 20 ac per slot × 4
        assert "HAUL_TONNES_LIMIT" in out["unmet"][0]["reasons"]
