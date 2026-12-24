"""Pre-merge maintenance integration regressions (P04 conditional
approval, 2026-12-24): started-slot exclusion in live reconciliation,
horizon-tied freshness, the three-plan reconciliation chain, honest
performed-work references, scenario assumption retention/removal, and the
reachable-but-explicit operational readiness path.
"""

import datetime as dt

import pytest
from conftest import login
from fastapi.testclient import TestClient

from api.app import clock
from api.app.config import Settings
from api.app.main import create_app

HORIZON_START = "2027-09-15T14:00:00Z"
HORIZON_END = "2027-09-15T18:00:00Z"


@pytest.fixture()
def owner(seeded_db):
    client = TestClient(create_app(Settings(database_url=seeded_db, signals_mode="PUBLIC")))
    login(client, "U_FARM_A_OWNER")
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    yield client
    clock.clear()


def _ingest(client):
    now = dt.datetime.now(dt.UTC)
    res = client.post(
        "/api/v1/signals/public/ingest",
        json={
            "source_name": "ECCC manual download",
            "license": "Open Government Licence – Canada",
            "records": [
                {
                    "variable": "precip_probability",
                    "value": 0.2,
                    "unit": "fraction",
                    "issued_at": now.isoformat(),
                    "valid_from": "2027-09-15T13:30:00Z",
                    "valid_to": "2027-09-15T18:30:00Z",
                }
            ],
        },
    )
    assert res.status_code == 200, res.text[:300]


def _confirm_windows(client, fields=("F1", "F2")):
    _ingest(client)
    for field_ref in fields:
        client.post("/api/v1/signals/readiness", json={"field_ref": field_ref, "status": "READY"})
        ev = client.post(
            "/api/v1/signals/windows/evaluate",
            json={
                "field_ref": field_ref,
                "window_start": HORIZON_START,
                "window_end": HORIZON_END,
                "slot_minutes": 60,
            },
        )
        assert ev.status_code == 200, ev.text[:300]
    for field_ref in fields:
        for w in client.get("/api/v1/signals/windows").json()["items"]:
            if (
                w["field_ref"] == field_ref
                and w["provenance"] == "FORECAST_CANDIDATE"
                and w["result"] == "ELIGIBLE"
                and not w["stale"]
                and not w["expired"]
            ):
                res = client.post(
                    "/api/v1/signals/windows/confirm",
                    json={
                        "assessment_id": w["id"],
                        "expected_state_version": w["state_version"],
                    },
                )
                assert res.status_code == 200, res.text[:300]


def _generate(client, **overrides):
    res = client.post("/api/v1/plans/generate", json={"source": "FARM_DATA", **overrides})
    assert res.status_code == 200, res.text[:400]
    return res.json()


def _replan(client, plan_id, changes):
    res = client.post(f"/api/v1/plans/{plan_id}/replan", json=changes)
    assert res.status_code == 200, res.text[:400]
    return res.json()


class TestMaintenanceAStartedSlots:
    def test_started_slot_excluded_from_reconciled_candidate(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _generate(owner)
        assert plan["totals"]["fulfilled_ac"] == 160.0
        # 14:30 — slot 0 (14:00–15:00) has STARTED but its window is still
        # valid; the explicit temporal guard must exclude it anyway.
        clock.set_now(dt.datetime(2027, 9, 15, 14, 30, tzinfo=dt.UTC))
        login(owner, "U_FARM_A_OWNER")
        owner.headers.update({"X-CSRF-Token": owner.cookies.get("prairieops_csrf")})
        candidate = _replan(owner, plan["id"], {"performed_ac": {"F1": 1.0}})
        used_slots = {a["slot"] for a in candidate["assignments"]}
        assert 0 not in used_slots  # started slot never scheduled
        assert used_slots == {1, 2, 3}  # later slots remain schedulable
        # F1's window covers slots 0-1: after the started slot is excluded
        # only slot 1 remains → 40 of its 79 remaining acres.
        assert candidate["totals"]["by_task_ac"]["F1"] == 40.0
        assert candidate["totals"]["fulfilled_ac"] == 120.0

    def test_hypothetical_window_override_cannot_resurrect_started_slot(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _generate(owner)
        clock.set_now(dt.datetime(2027, 9, 15, 14, 30, tzinfo=dt.UTC))
        login(owner, "U_FARM_A_OWNER")
        owner.headers.update({"X-CSRF-Token": owner.cookies.get("prairieops_csrf")})
        candidate = _replan(
            owner,
            plan["id"],
            {"window_changes": [{"task_id": "F1", "eligible_slots": [0, 1, 2, 3]}]},
        )
        used_slots = {a["slot"] for a in candidate["assignments"]}
        assert 0 not in used_slots
        # The override remains a scenario assumption (never operational).
        assert "HYPOTHETICAL_CHANGES_APPLIED" in " ".join(candidate["blocking"])

    def test_future_plan_not_expired_at_unrelated_clock_boundary(self, seeded_db, owner):
        # Work ONLY in later slots (C1 available 16:00–18:00): the plan
        # stays time-fresh past the early clock boundaries because no
        # scheduled slot has started, then goes outdated when slot 2 does.
        _confirm_windows(owner)
        rows = owner.get("/api/v1/farm/availability").json()["items"]
        for row in rows:
            if row["resource_type"] == "MACHINE" and row["resource_ref"] == "C1":
                owner.delete(f"/api/v1/farm/availability/{row['id']}")
        owner.post(
            "/api/v1/farm/availability",
            json={
                "resource_type": "MACHINE",
                "resource_ref": "C1",
                "start_at": "2027-09-15T16:00:00Z",
                "end_at": "2027-09-15T18:00:00Z",
            },
        )
        plan = _generate(owner)
        used = {a["slot"] for a in plan["assignments"]}
        assert used == {2, 3}
        # 13:30 — the old fresh_until boundary (the next slot boundary
        # after the capture) has passed, but the horizon has not even
        # started: no scheduled slot has started, no window has expired —
        # NOT elapsed-outdated (time checks are horizon-tied).
        clock.set_now(dt.datetime(2027, 9, 15, 13, 30, tzinfo=dt.UTC))
        login(owner, "U_FARM_A_OWNER")
        owner.headers.update({"X-CSRF-Token": owner.cookies.get("prairieops_csrf")})
        detail = owner.get(f"/api/v1/plans/{plan['id']}").json()
        assert detail["outdated"] is False, detail["outdated_reasons"]
        # 16:30 — slot 2 with scheduled work has started: outdated.
        clock.set_now(dt.datetime(2027, 9, 15, 16, 30, tzinfo=dt.UTC))
        login(owner, "U_FARM_A_OWNER")
        owner.headers.update({"X-CSRF-Token": owner.cookies.get("prairieops_csrf")})
        detail = owner.get(f"/api/v1/plans/{plan['id']}").json()
        assert detail["outdated"] is True
        assert "elapsed_scheduled_slots" in " ".join(detail["outdated_reasons"])


class TestMaintenanceBReconciliationChain:
    def test_three_plan_chain_no_resurrection_no_restore(self, seeded_db, owner):
        _confirm_windows(owner)
        p1 = _generate(owner)
        assert p1["totals"]["fulfilled_ac"] == 160.0

        # Plan 2: manually reported performed work + an outage that P02
        # does not reflect yet.
        p2 = _replan(
            owner,
            p1["id"],
            {
                "performed_ac": {"F1": 40.0},
                "machine_outages": [{"machine_id": "C1", "slots": [2, 3]}],
            },
        )
        assert p2["totals"]["by_task_ac"]["F1"] == 40.0  # 80 - 40 manual
        assert p2["totals"]["fulfilled_ac"] == 80.0
        assert not {a["slot"] for a in p2["assignments"]} & {2, 3}

        # Plan 3: another change, P02 still reflects NOTHING — the manual
        # reduction and the outage must not be silently resurrected.
        p3 = _replan(owner, p2["id"], {"performed_ac": {"F2": 20.0}})
        assert p3["totals"]["by_task_ac"]["F1"] == 40.0  # carried, not resurrected
        assert p3["totals"]["by_task_ac"]["F2"] == 40.0  # 80 - 20 manual
        used = {a["slot"] for a in p3["assignments"]}
        assert not used & {2, 3}  # unresolved outage still respected
        # The reconciliation record is explicit about what was carried.
        rec = p3["reconciliation"]["performed_ac"]["F1"]
        assert rec["carried_pending_ac"] == 40.0
        assert rec["newly_subtracted_ac"] == 40.0
        assert p3["reconciliation"]["carried_unresolved_changes"]

        # When P02 subsequently records the work, it is never subtracted
        # twice: replanning P3 with the SAME 40 ac report resolves the
        # carried claim instead of re-applying it.
        tasks = owner.get("/api/v1/farm/tasks").json()["items"]
        f1 = next(t for t in tasks if t["ref"] == "F1")
        owner.patch(
            "/api/v1/farm/tasks/F1",
            json={"completed_area_ac": 40.0, "expected_version": f1["state_version"]},
        )
        p4 = _replan(owner, p3["id"], {"performed_ac": {"F1": 40.0}})
        rec4 = p4["reconciliation"]["performed_ac"]["F1"]
        assert rec4["p02_recorded_since_candidate_ac"] == 40.0
        assert rec4["newly_subtracted_ac"] == 0.0  # no double subtraction
        assert p4["totals"]["by_task_ac"]["F1"] == 40.0

    def test_unknown_performed_reference_rejected(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _generate(owner)
        res = owner.post(
            f"/api/v1/plans/{plan['id']}/replan",
            json={"performed_ac": {"GHOST-TASK": 10.0}},
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "invalid_input"
        assert "unknown task" in res.json()["error"]["message"]

    def test_scenario_assumptions_retained_then_explicitly_discarded(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _generate(owner)
        p2 = _replan(
            owner,
            plan["id"],
            {
                "readiness_changes": [{"task_id": "F1", "readiness": "READY"}],
                "window_changes": [{"task_id": "F1", "eligible_slots": [0, 1, 2, 3]}],
            },
        )
        assert p2["execution_ready"] is False
        # A further replan RETAINS the hypothetical assumptions (the
        # chain stays a scenario — never silently operational).
        p3 = _replan(owner, p2["id"], {"performed_ac": {"F1": 5.0}})
        assert p3["execution_ready"] is False
        assert "HYPOTHETICAL_CHANGES_APPLIED" in " ".join(p3["blocking"])
        # Explicit removal (the documented discard flag) drops them.
        p4 = _replan(
            owner,
            p3["id"],
            {"discard_scenario_changes": True, "performed_ac": {"F1": 5.0}},
        )
        assert p4["reconciliation"]["scenario_discarded"] is True
        assert not any("HYPOTHETICAL_CHANGES_APPLIED" in b for b in p4["blocking"])

    def test_completed_task_reference_explicitly_accounted(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _generate(owner)
        # Record ALL of F1's work in P02 → the task completes and leaves
        # the schedulable set.
        tasks = owner.get("/api/v1/farm/tasks").json()["items"]
        f1 = next(t for t in tasks if t["ref"] == "F1")
        owner.patch(
            "/api/v1/farm/tasks/F1",
            json={"completed_area_ac": 80.0, "expected_version": f1["state_version"]},
        )
        candidate = _replan(owner, plan["id"], {"performed_ac": {"F1": 10.0}})
        accounted = candidate["reconciliation"]["accounted_task_refs"]
        assert any(a["task_id"] == "F1" for a in accounted)
        assert candidate["totals"]["by_task_ac"].get("F1", 0.0) == 0.0


class TestMaintenanceCReachableReadiness:
    def test_fully_specified_farm_candidate_reaches_operational_readiness(self, seeded_db, owner):
        _confirm_windows(owner)
        owner.post(
            "/api/v1/farm/storage",
            json={"ref": "BIN1", "kind": "STORAGE", "name": "Grain bin", "capacity_tonnes": 320},
        )
        plan = _generate(
            owner,
            travel_setup_minutes=0,
            yield_t_per_ac=2.0,
            usable_storage_tonnes=320.0,
            haul_capacity_tonnes_per_slot=500.0,
        )
        # Every constraint explicitly supplied and validated; the live
        # farm plan is verified, current and operationally ready.
        assert plan["status"] == "OK"
        assert plan["totals"]["fulfilled_ac"] == 160.0
        assert plan["unknowns"] == []
        assert plan["blocking"] == []
        assert plan["verification"]["verified"] is True
        assert plan["execution_ready"] is True
        # The supplied assumptions carry their provenance.
        assert plan["assumptions"]["storage_interpretation"] == (
            "explicitly supplied usable (free) storage capacity"
        )
        assert plan["assumptions"]["haul_interpretation"] == (
            "explicitly supplied per-slot haul throughput"
        )
        # The demo context is EXPLICITLY labeled on the plan and stays
        # separate from the operational-readiness semantics: nothing
        # unlabeled claims realness, and no demo branch exists in the
        # verifier — readiness means the same thing for a real org.
        assert plan["provenance"]["demo"] is True  # this app runs demo mode
        assert "demo" in plan["provenance"]  # the distinction is recorded

    def test_explicit_inputs_survive_recapture_for_freshness(self, seeded_db, owner):
        _confirm_windows(owner)
        owner.post(
            "/api/v1/farm/storage",
            json={"ref": "BIN1", "kind": "STORAGE", "name": "Grain bin", "capacity_tonnes": 320},
        )
        plan = _generate(
            owner,
            travel_setup_minutes=0,
            yield_t_per_ac=2.0,
            usable_storage_tonnes=320.0,
            haul_capacity_tonnes_per_slot=500.0,
        )
        detail = owner.get(f"/api/v1/plans/{plan['id']}").json()
        assert detail["outdated"] is False, detail[
            "outdated_reasons"
        ]  # recapture kept the explicit inputs
        snapshot = owner.get(f"/api/v1/plans/snapshots/{plan['snapshot_id']}").json()["snapshot"]
        assert snapshot["storage_capacity_tonnes"] == 320.0
        assert snapshot["haul_capacity_tonnes_per_slot"] == 500.0

    def test_nominal_storage_still_requires_explicit_confirmation_for_readiness(
        self, seeded_db, owner
    ):
        _confirm_windows(owner)
        owner.post(
            "/api/v1/farm/storage",
            json={"ref": "BIN1", "kind": "STORAGE", "name": "Grain bin", "capacity_tonnes": 320},
        )
        plan = _generate(owner, yield_t_per_ac=2.0)
        # Without the explicit input the recorded nominal assumption
        # applies — modeled, but its provenance says exactly what it is.
        assert plan["assumptions"]["storage_interpretation"].startswith("nominal recorded")
        assert "HAUL_UNMODELED" in plan["blocking"]
        assert plan["execution_ready"] is False
