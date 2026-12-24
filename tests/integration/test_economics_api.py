"""P05 economics and decision-memory integration regressions:

- P05-T04: scenario branches — immutable baseline, no live record changed.
- P05-T05: the approval matrix — exact authorized candidate only.
- P05-T06: actual observations ledger, planned vs observed, replan
  without double counting or auto approval.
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


@pytest.fixture()
def operator(seeded_db, owner):
    client = TestClient(create_app(Settings(database_url=seeded_db, signals_mode="PUBLIC")))
    login(client, "U_FARM_A_OPERATOR")
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    return client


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


def _confirm_windows(client):
    _ingest(client)
    for field_ref in ("F1", "F2"):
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
    for field_ref in ("F1", "F2"):
        for w in client.get("/api/v1/signals/windows").json()["items"]:
            if (
                w["field_ref"] == field_ref
                and w["provenance"] == "FORECAST_CANDIDATE"
                and w["result"] == "ELIGIBLE"
                and not w["stale"]
                and not w["expired"]
            ):
                client.post(
                    "/api/v1/signals/windows/confirm",
                    json={
                        "assessment_id": w["id"],
                        "expected_state_version": w["state_version"],
                    },
                )


def _ready_plan(client):
    """A fully specified, current, verified, execution-ready FARM_DATA
    plan (explicit capacity inputs per the P04 maintenance)."""
    client.post(
        "/api/v1/farm/storage",
        json={"ref": "BIN1", "kind": "STORAGE", "name": "Grain bin", "capacity_tonnes": 320},
    )
    res = client.post(
        "/api/v1/plans/generate",
        json={
            "source": "FARM_DATA",
            "travel_setup_minutes": 0,
            "yield_t_per_ac": 2.0,
            "usable_storage_tonnes": 320.0,
            "haul_capacity_tonnes_per_slot": 500.0,
        },
    )
    assert res.status_code == 200, res.text[:400]
    plan = res.json()
    assert plan["execution_ready"] is True, plan.get("blocking")
    return plan


def _partial_plan(client):
    """A plan with unmet work (partial): C1 down in slots 1-3."""
    _replace_machine_availability(
        client,
        [
            {
                "resource_type": "MACHINE",
                "resource_ref": "C1",
                "start_at": "2027-09-15T14:00:00Z",
                "end_at": "2027-09-15T15:00:00Z",
            }
        ],
    )
    res = client.post(
        "/api/v1/plans/generate",
        json={
            "source": "FARM_DATA",
            "travel_setup_minutes": 0,
            "yield_t_per_ac": 2.0,
            "usable_storage_tonnes": 320.0,
            "haul_capacity_tonnes_per_slot": 500.0,
        },
    )
    assert res.status_code == 200, res.text[:400]
    plan = res.json()
    assert plan["blocking"] == [], plan["blocking"]  # only unmet work remains
    return plan


def _replace_machine_availability(client, intervals):
    """Replace the MACHINE availability rows (operators untouched)."""
    rows = client.get("/api/v1/farm/availability").json()["items"]
    for row in rows:
        if row["resource_type"] == "MACHINE":
            client.delete(f"/api/v1/farm/availability/{row['id']}")
    for interval in intervals:
        res = client.post("/api/v1/farm/availability", json=interval)
        assert res.status_code == 200, res.text[:200]


class TestP05T04ScenarioBranches:
    def test_branch_compare_discard_leaves_baseline_immutable(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _ready_plan(owner)
        baseline_snapshot = owner.get(f"/api/v1/plans/snapshots/{plan['snapshot_id']}").json()
        fields_before = owner.get("/api/v1/farm/fields").json()["items"]

        # Branch: a hypothetical outage that P02 does not reflect.
        res = owner.post(
            "/api/v1/economics/scenarios",
            json={
                "name": "C1 outage what-if",
                "base_plan_id": plan["id"],
                "changes": {"machine_outages": [{"machine_id": "C1", "slots": [1, 2]}]},
            },
        )
        assert res.status_code == 200, res.text[:400]
        branch = res.json()
        assert branch["result"]["modeled"] is True
        assert "MODELED what-if" in branch["result"]["modeled_note"]
        # The MODELED branch schedules less (C1 out in slots 1-2).
        assert branch["result"]["totals"]["fulfilled_ac"] < plan["totals"]["fulfilled_ac"]

        # The baseline plan and snapshot are byte-identical, and no live
        # farm record changed.
        assert (
            owner.get(f"/api/v1/plans/snapshots/{plan['snapshot_id']}").json() == baseline_snapshot
        )
        detail = owner.get(f"/api/v1/plans/{plan['id']}").json()
        assert detail["outdated"] is False
        assert owner.get("/api/v1/farm/fields").json()["items"] == fields_before

        # Rename, then discard: the record stays for audit, the list
        # hides it, and the baseline is still untouched.
        res = owner.patch(
            f"/api/v1/economics/scenarios/{branch['id']}",
            json={"name": "renamed what-if", "expected_version": branch["state_version"]},
        )
        assert res.status_code == 200
        res = owner.post(f"/api/v1/economics/scenarios/{branch['id']}/discard")
        assert res.status_code == 200
        assert res.json()["status"] == "DISCARDED"
        listed = owner.get("/api/v1/economics/scenarios").json()["items"]
        assert all(s["id"] != branch["id"] for s in listed)
        assert (
            owner.get(f"/api/v1/plans/snapshots/{plan['snapshot_id']}").json() == baseline_snapshot
        )

    def test_invalid_branch_changes_rejected(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _ready_plan(owner)
        res = owner.post(
            "/api/v1/economics/scenarios",
            json={
                "name": "bad",
                "base_plan_id": plan["id"],
                "changes": {"machine_outages": [{"machine_id": "NOPE", "slots": [1]}]},
            },
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "invalid_input"


class TestP05T05PlanApproval:
    def test_exact_authorized_approval_succeeds(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _ready_plan(owner)
        res = owner.post(
            f"/api/v1/plans/{plan['id']}/approve",
            json={"expected_version": plan["version"], "rationale": "dry window, full crew"},
        )
        assert res.status_code == 200, res.text[:400]
        decision = res.json()
        assert decision["status"] == "ACTIVE"
        assert decision["partial"] is False
        assert decision["plan_version"] == plan["version"]

        # The decision ledger lists it; the plan.approved event exists.
        decisions = owner.get("/api/v1/decisions").json()["items"]
        assert any(d["id"] == decision["id"] for d in decisions)

        # Re-approval supersedes (old versions retained, never deleted).
        res = owner.post(
            f"/api/v1/plans/{plan['id']}/approve",
            json={"expected_version": plan["version"], "rationale": "re-affirmed"},
        )
        assert res.status_code == 200
        decisions = owner.get("/api/v1/decisions").json()["items"]
        statuses = {d["status"] for d in decisions if d["plan_id"] == plan["id"]}
        assert statuses == {"ACTIVE", "SUPERSEDED"}

        # Withdrawal works with a reason.
        active = next(d for d in decisions if d["status"] == "ACTIVE")
        res = owner.post(
            f"/api/v1/decisions/{active['id']}/withdraw",
            json={"reason": "operator unavailable"},
        )
        assert res.status_code == 200
        assert res.json()["status"] == "WITHDRAWN"
        assert res.json()["withdraw_reason"] == "operator unavailable"

    def test_stale_version_rejected(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _ready_plan(owner)
        res = owner.post(
            f"/api/v1/plans/{plan['id']}/approve",
            json={"expected_version": plan["version"] + 3, "rationale": "stale"},
        )
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "version_conflict"

    def test_unauthorized_role_rejected(self, seeded_db, owner, operator):
        _confirm_windows(owner)
        plan = _ready_plan(owner)
        res = operator.post(
            f"/api/v1/plans/{plan['id']}/approve",
            json={"expected_version": plan["version"], "rationale": "not my call"},
        )
        assert res.status_code == 403

    def test_unverified_candidate_rejected(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _ready_plan(owner)
        # Corrupt the stored verification to simulate an unverified
        # candidate reaching the approval endpoint.
        import json as _json

        from api.app.db import create_session_factory
        from api.app.modules.planner.models import PlanResult

        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            row = session.get(PlanResult, plan["id"])
            result = _json.loads(row.result_json)
            result["verification"]["verified"] = False
            result["verification"]["violations"] = [
                {"code": "MACHINE_CAPACITY_EXCEEDED", "detail": {}}
            ]
            row.result_json = _json.dumps(result)
            session.commit()
        res = owner.post(
            f"/api/v1/plans/{plan['id']}/approve",
            json={"expected_version": plan["version"]},
        )
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "plan_not_verified"

    def test_partial_requires_explicit_acknowledgment(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _partial_plan(owner)
        assert plan["totals"]["unmet_ac"] > 0

        # without acknowledgment → rejected
        res = owner.post(
            f"/api/v1/plans/{plan['id']}/approve",
            json={"expected_version": plan["version"], "rationale": "go"},
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "partial_needs_acknowledgment"

        # wrong acreage in the acknowledgment → rejected
        res = owner.post(
            f"/api/v1/plans/{plan['id']}/approve",
            json={
                "expected_version": plan["version"],
                "partial": True,
                "acknowledged_unmet": [
                    {"task_id": u["task_id"], "unmet_ac": u["unmet_ac"] + 10} for u in plan["unmet"]
                ],
            },
        )
        assert res.status_code == 422

        # exact acknowledgment → approved as PARTIAL
        res = owner.post(
            f"/api/v1/plans/{plan['id']}/approve",
            json={
                "expected_version": plan["version"],
                "partial": True,
                "acknowledged_unmet": [
                    {"task_id": u["task_id"], "unmet_ac": u["unmet_ac"]} for u in plan["unmet"]
                ],
                "rationale": "accepting the outage",
            },
        )
        assert res.status_code == 200, res.text[:400]
        assert res.json()["partial"] is True

    def test_unknown_constraints_block_approval(self, seeded_db, owner):
        _confirm_windows(owner)
        # A plan with unmodeled constraints (no capacity inputs).
        res = owner.post("/api/v1/plans/generate", json={"source": "FARM_DATA"})
        assert res.status_code == 200
        plan = res.json()
        assert plan["blocking"]  # STORAGE_UNMODELED etc.
        res = owner.post(
            f"/api/v1/plans/{plan['id']}/approve",
            json={"expected_version": plan["version"]},
        )
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "unknown_hard_constraints"


class TestP05T06OutcomeLedger:
    def test_actual_observation_ledger_and_replan(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _ready_plan(owner)
        approve = owner.post(
            f"/api/v1/plans/{plan['id']}/approve",
            json={"expected_version": plan["version"], "rationale": "approved for execution"},
        )
        assert approve.status_code == 200
        decision = approve.json()

        # Record the actual 40 completed acres with provenance.
        res = owner.post(
            "/api/v1/outcomes",
            json={
                "plan_id": plan["id"],
                "task_ref": "F1",
                "completed_area_ac": 40.0,
                "hours": 1.5,
                "cost_cad": 300.0,
                "evidence_type": "INVOICE",
                "evidence_ref": "INV-2027-0915-01",
            },
        )
        assert res.status_code == 200, res.text[:400]
        outcome = res.json()
        assert outcome["evidence_type"] == "INVOICE"

        # The ledger shows modeled vs observed side by side — never
        # blended, never labeled causal savings.
        ledger = owner.get(f"/api/v1/outcomes?plan_id={plan['id']}").json()
        assert ledger["observed_by_task_ac"]["F1"] == 40.0
        assert ledger["modeled"]["fulfilled_ac"] == plan["totals"]["fulfilled_ac"]
        assert "never proof of causal savings" in ledger["modeled"]["note"]

        # Aggregate limit: observations beyond the task's declared area
        # are rejected (no double counting).
        res = owner.post(
            "/api/v1/outcomes",
            json={"plan_id": plan["id"], "task_ref": "F1", "completed_area_ac": 500.0},
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "aggregate_limit_exceeded"

        # Unknown task reference rejected.
        res = owner.post(
            "/api/v1/outcomes",
            json={"task_ref": "GHOST", "completed_area_ac": 1.0},
        )
        assert res.status_code == 422

        # Corrections are new versions, not edits.
        res = owner.post(
            "/api/v1/outcomes",
            json={
                "plan_id": plan["id"],
                "task_ref": "F1",
                "completed_area_ac": 45.0,
                "evidence_type": "USER_ENTRY",
                "correction_of_id": outcome["id"],
            },
        )
        assert res.status_code == 200
        ledger = owner.get(f"/api/v1/outcomes?plan_id={plan['id']}").json()
        assert ledger["observed_by_task_ac"]["F1"] == 45.0  # replaced, not added

        # Replan after the observation: the recorded work is never
        # scheduled again (P02 reconciliation), and the replan is a
        # CANDIDATE — never auto-approved.
        replan = owner.post(
            f"/api/v1/plans/{plan['id']}/replan",
            json={"performed_ac": {"F1": 40.0}},
        )
        assert replan.status_code == 200, replan.text[:400]
        candidate = replan.json()
        assert candidate["totals"]["by_task_ac"]["F1"] < plan["totals"]["by_task_ac"]["F1"]
        decisions = owner.get("/api/v1/decisions").json()["items"]
        assert not any(d["plan_id"] == candidate["id"] for d in decisions)


class TestP05ComparatorAPI:
    """T01–T03 through the API surface: exact fixture numbers, honest
    labels and structured validation."""

    def test_compare_fixture_numbers(self, seeded_db, owner):
        res = owner.post(
            "/api/v1/economics/compare",
            json={
                "baseline": {"exposed_ac": 400, "incremental_service_cad": 0},
                "alternative": {"exposed_ac": 100, "incremental_service_cad": 3500},
                "assumed_conditional_loss_cad_per_ac": 40,
                "event_probability": 0.4,
                "sensitivity_probabilities": [0, 0.1, 0.4],
            },
        )
        assert res.status_code == 200, res.text[:400]
        body = res.json()
        assert body["baseline"]["total_cad"] == "6400.00"
        assert body["alternative"]["total_cad"] == "5100.00"
        assert body["modeled_advantage_cad"] == "1300.00"
        assert body["break_even"]["status"] == "OK"
        assert "NOT an observed or realized saving" in body["modeled_advantage_note"]
        assert len(body["sensitivity"]) == 3

    def test_compare_invalid_inputs_rejected(self, seeded_db, owner):
        res = owner.post(
            "/api/v1/economics/compare",
            json={
                "baseline": {"exposed_ac": 400, "incremental_service_cad": -1},
                "alternative": {"exposed_ac": 100},
                "assumed_conditional_loss_cad_per_ac": 40,
                "event_probability": 0.4,
            },
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "invalid_input"
        res = owner.post(
            "/api/v1/economics/compare",
            json={
                "baseline": {"exposed_ac": 400},
                "alternative": {"exposed_ac": 100},
                "assumed_conditional_loss_cad_per_ac": 40,
                "event_probability": 1.5,
            },
        )
        assert res.status_code == 422

    def test_compare_scenario_set_must_sum_to_one(self, seeded_db, owner):
        res = owner.post(
            "/api/v1/economics/compare",
            json={
                "baseline": {"exposed_ac": 400},
                "alternative": {"exposed_ac": 100},
                "assumed_conditional_loss_cad_per_ac": 40,
                "scenarios": [
                    {"id": "a", "event_probability": 0.5},
                    {"id": "b", "event_probability": 0.4},
                ],
            },
        )
        assert res.status_code == 422
        assert "sum to 1" in res.json()["error"]["message"]

    def test_compare_zero_exposure_difference(self, seeded_db, owner):
        res = owner.post(
            "/api/v1/economics/compare",
            json={
                "baseline": {"exposed_ac": 400},
                "alternative": {"exposed_ac": 400, "incremental_service_cad": 100},
                "assumed_conditional_loss_cad_per_ac": 40,
                "event_probability": 0.4,
            },
        )
        assert res.status_code == 200
        assert res.json()["break_even"]["status"] == "NOT_APPLICABLE"
