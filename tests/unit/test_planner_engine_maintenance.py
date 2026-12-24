"""Pre-merge maintenance regressions (P04 conditional approval, 2026-12-24).

Maintenance A — started-slot temporal guard (lifecycle helpers).
Maintenance D — unrounded acreage totals, verified-fallback baseline
exposure, honest TIMEOUT when the lazy move enumeration dies on budget.
"""

import datetime as dt

import api.app.modules.planner.engine as eng
from api.app.modules.planner import snapshot as ps
from api.app.modules.planner.engine import _State as EngineState
from api.app.modules.planner.engine import solve
from api.app.modules.planner.lifecycle import _clip_started_slots
from api.app.modules.planner.verifier import verify
from tests.unit.test_planner_engine import fixture_case


class TestMaintenanceAStartedSlots:
    def _snap(self):
        return ps.normalize_case(fixture_case())

    def test_clip_removes_started_slots_keeps_future(self):
        snap = self._snap()
        now = dt.datetime.fromisoformat(snap["horizon_start"].replace("Z", "+00:00"))
        now = now + dt.timedelta(minutes=30)  # slot 0 has started
        # a hypothetical override listing every slot…
        for task in snap["tasks"]:
            task["eligible_slots"] = [0, 1, 2, 3]
        _clip_started_slots(snap, now)
        assert snap["tasks"][0]["eligible_slots"] == [1, 2, 3]
        assert snap["tasks"][1]["eligible_slots"] == [1, 2, 3]

    def test_clip_keeps_all_slots_before_horizon(self):
        snap = self._snap()
        now = dt.datetime.fromisoformat(snap["horizon_start"].replace("Z", "+00:00"))
        now = now - dt.timedelta(minutes=1)
        for task in snap["tasks"]:
            task["eligible_slots"] = [0, 1, 2, 3]
        _clip_started_slots(snap, now)
        assert snap["tasks"][0]["eligible_slots"] == [0, 1, 2, 3]

    def test_case_historical_timeline_survives(self):
        # CASE replay keeps its explicitly historical timeline: a past
        # horizon still normalizes and solves (no temporal guard applied).
        case = fixture_case()
        case["horizon_start"] = "2020-09-15T14:00:00Z"
        snap = ps.normalize_case(case)
        out = solve(snap, time_limit_s=2.0)
        assert out["verification"]["verified"] is True
        assert out["totals"]["fulfilled_ac"] == 160.0


class TestMaintenanceDUnroundedTotals:
    def test_over_completion_through_rounding_is_rejected(self):
        # remaining 40 ac; two assignments of 20.005 ac each: the raw sum
        # is 40.01 — over-completion that per-step rounding could conceal
        # (round(20.005 + 20.005, 2) == 40.0).
        snap = ps.normalize_case(
            {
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
        corrupted = [
            {
                "task_id": "T1",
                "field_ref": "T1",
                "slot": 0,
                "slot_start": "2027-09-15T14:00:00+00:00",
                "slot_end": "2027-09-15T15:00:00+00:00",
                "machine_id": "C1",
                "operator_id": "O1",
                "area_ac": 20.005,
            },
            {
                "task_id": "T1",
                "field_ref": "T1",
                "slot": 1,
                "slot_start": "2027-09-15T15:00:00+00:00",
                "slot_end": "2027-09-15T16:00:00+00:00",
                "machine_id": "C1",
                "operator_id": "O1",
                "area_ac": 20.005,
            },
        ]
        report = verify(snap, corrupted)
        assert any(v["code"] == "AREA_OVER_REMAINING" for v in report["violations"])

    def test_engine_totals_report_honest_sums(self):
        snap = ps.normalize_case(fixture_case())
        out = solve(snap, time_limit_s=2.0)
        raw = sum(a["area_ac"] for a in out["assignments"])
        assert out["totals"]["fulfilled_ac"] == round(raw, 2)
        per_task = {}
        for a in out["assignments"]:
            per_task[a["task_id"]] = per_task.get(a["task_id"], 0.0) + a["area_ac"]
        assert out["totals"]["by_task_ac"] == {k: round(v, 2) for k, v in per_task.items()}


class TestMaintenanceDVerifiedFallbackBaseline:
    def test_invalid_baseline_never_exposed_as_valid(self, monkeypatch):
        """An invalid greedy baseline must not appear downstream as a
        valid baseline: the published `baseline` block is the verified
        fallback and the invalid state's diagnostics live separately."""
        snap = ps.normalize_case(fixture_case())

        def broken_baseline(snapshot, deadline=None):
            state = EngineState(snapshot)
            state.assign("F1", "C1", "O1", 0, 999.0)  # over capacity
            return state

        monkeypatch.setattr(eng, "greedy_baseline", broken_baseline)
        out = solve(snap, time_limit_s=2.0)
        # the baseline block is the verified EMPTY fallback…
        assert out["baseline"]["totals"]["fulfilled_ac"] == 0.0
        assert out["baseline"]["verification"]["verified"] is True
        # …the invalid state is preserved as separate diagnostics…
        assert out["baseline_invalid_diagnostics"] is not None
        codes = [
            v["code"] for v in out["baseline_invalid_diagnostics"]["verification"]["violations"]
        ]
        assert "MACHINE_CAPACITY_EXCEEDED" in codes
        assert out["baseline_invalid_diagnostics"]["totals"]["by_task_ac"]["F1"] == 999.0
        assert "MACHINE_CAPACITY_EXCEEDED" in out["solver"]["baseline_invalid_reasons"]
        # …and the final result is a verified, honest no-work plan.
        assert out["verification"]["verified"] is True
        assert out["assignments"] == []

    def test_valid_baseline_exposed_normally(self):
        out = solve(ps.normalize_case(fixture_case()), time_limit_s=2.0)
        assert out["baseline"]["totals"]["fulfilled_ac"] == 160.0
        assert out["baseline"]["verification"]["verified"] is True
        assert out["baseline_invalid_diagnostics"] is None
        assert out["solver"]["baseline_invalid_reasons"] == []


class TestMaintenanceDHonestTimeout:
    def test_timeout_reported_when_generator_dies_on_budget(self, monkeypatch):
        """The deadline can expire inside the lazy move generator (no
        further move yielded) — the loop then ends with improved=False,
        which must still report TIMEOUT, not CONVERGED (Maintenance D)."""
        snap = ps.normalize_case(fixture_case())
        real_moves = eng._candidate_moves

        def dying_generator(state, deadline):
            first = next(iter(real_moves(state, deadline)), None)
            if first is not None:
                yield first
            # burn the remaining budget, then end the enumeration without
            # yielding anything further — exactly the mid-enumeration
            # expiry path the honest-status check must cover.
            import time

            time.sleep(deadline.limit + 0.02)

        monkeypatch.setattr(eng, "_candidate_moves", dying_generator)
        out = solve(snap, time_limit_s=0.2)
        assert out["solver"]["status"] == "TIMEOUT"
        assert out["verification"]["verified"] is True

    def test_timeout_after_accepted_move_is_reported(self, monkeypatch):
        # The improvement scenario: iteration 1 ACCEPTS a move (the outer
        # loop continues); iteration 2's generator dies on budget without
        # yielding — the honest status must be TIMEOUT (Maintenance D).
        snap = ps.normalize_case(
            {
                "horizon_start": "2027-09-15T14:00:00Z",
                "slot_minutes": 60,
                "slot_count": 3,
                "tasks": [
                    {
                        "id": "A",
                        "remaining_area_ac": 80,
                        "eligible_slots": [0, 1, 2],
                        "priority": 2,
                    },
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
        )
        real_moves = eng._candidate_moves
        calls = {"n": 0}

        def one_then_die(state, deadline):
            import time

            calls["n"] += 1
            if calls["n"] > 1:
                time.sleep(deadline.limit + 0.02)
                return
            yield from real_moves(state, deadline)

        monkeypatch.setattr(eng, "_candidate_moves", one_then_die)
        out = solve(snap, time_limit_s=2.0)
        assert calls["n"] == 2  # an accepted move led to a second iteration
        assert out["solver"]["status"] == "TIMEOUT"
        assert out["verification"]["verified"] is True

    def test_converged_when_budget_survives(self):
        out = solve(ps.normalize_case(fixture_case()), time_limit_s=5.0)
        assert out["solver"]["status"] in ("CONVERGED", "ITERATION_LIMIT")
        assert out["solver"]["optimality_claimed"] is False
