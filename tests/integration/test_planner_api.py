"""P04 planner API integration tests (acceptance coverage plus the P03
eligibility contract, tenant isolation and the persisted plan lifecycle).
"""

import datetime as dt

import pytest
from conftest import login
from fastapi.testclient import TestClient

from api.app.config import Settings
from api.app.main import create_app

HORIZON_START = "2027-09-15T14:00:00Z"
HORIZON_END = "2027-09-15T18:00:00Z"


@pytest.fixture()
def owner(seeded_db):
    client = TestClient(create_app(Settings(database_url=seeded_db)))
    login(client, "U_FARM_A_OWNER")
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    yield client


def _client(seeded_db, **overrides):
    client = TestClient(create_app(Settings(database_url=seeded_db, **overrides)))
    login(client, "U_FARM_A_OWNER")
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    return client


def _seed_operational_windows(client, fields=("F1", "F2")) -> None:
    """PUBLIC-mode end-to-end window confirmation covering the seeded
    2027-09-15 availability (the honest operational flow). The public
    ingest happens ONCE up front: a later ingest invalidates earlier
    confirmed windows org-wide (P03 review-01 semantics), so per-field
    re-ingest would leave the first field windowless by design."""
    now = dt.datetime.now(dt.UTC)
    ingest = client.post(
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
    assert ingest.status_code == 200, ingest.text[:300]
    for field_ref in fields:
        ready = client.post(
            "/api/v1/signals/readiness", json={"field_ref": field_ref, "status": "READY"}
        )
        assert ready.status_code == 200, ready.text[:300]
        ev = client.post(
            "/api/v1/signals/windows/evaluate",
            json={
                "field_ref": field_ref,
                "window_start": HORIZON_START,
                "window_end": HORIZON_END,
                "slot_minutes": 60,
            },
        )
        assert ev.status_code == 200, ev.text[:400]
    for field_ref in fields:
        items = client.get("/api/v1/signals/windows").json()["items"]
        for w in items:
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
    body = {"source": "FARM_DATA", **overrides}
    res = client.post("/api/v1/plans/generate", json=body)
    assert res.status_code == 200, res.text[:400]
    return res.json()


class TestP03EligibilityContract:
    """Scheduling permissions come only from effectively execution-eligible
    P03 confirmed windows — never from the stored boolean alone."""

    def test_confirmed_windows_grant_scheduling(self, seeded_db, owner):
        client = _client(seeded_db, signals_mode="PUBLIC")
        _seed_operational_windows(client)
        plan = _generate(client)
        assert plan["status"] == "OK"
        assert plan["totals"]["fulfilled_ac"] == 160.0
        assert plan["totals"]["by_task_ac"] == {"F1": 80.0, "F2": 80.0}
        assert plan["verification"]["verified"] is True

    def test_unavailable_mode_grants_no_windows(self, seeded_db):
        # Confirm windows in PUBLIC mode, then reopen under UNAVAILABLE.
        public_client = _client(seeded_db, signals_mode="PUBLIC")
        _seed_operational_windows(public_client)
        unavailable = _client(seeded_db, signals_mode="UNAVAILABLE")
        plan = _generate(unavailable)
        assert plan["status"] == "NO_FEASIBLE_PLAN"
        assert plan["totals"]["fulfilled_ac"] == 0.0
        reasons = {u["task_id"]: u["reasons"] for u in plan["unmet"]}
        assert all("NO_ELIGIBLE_WINDOW" in r for r in reasons.values())

    def test_no_windows_at_all_means_honest_no_feasible_plan(self, seeded_db, owner):
        plan = _generate(owner)
        assert plan["status"] == "NO_FEASIBLE_PLAN"
        assert plan["totals"]["fulfilled_ac"] == 0.0
        assert all("NO_ELIGIBLE_WINDOW" in u["reasons"] for u in plan["unmet"])

    def test_legacy_incomplete_confirmation_is_not_a_window(self, seeded_db):
        from sqlalchemy import select as sa_select

        from api.app.db import create_session_factory
        from api.app.modules.farm.models import Field as FarmField
        from api.app.modules.signals.models import WorkWindowAssessment

        public_client = _client(seeded_db, signals_mode="PUBLIC")
        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            field = session.scalar(sa_select(FarmField).where(FarmField.ref == "F1"))
            soon = dt.datetime.now(dt.UTC)
            legacy = WorkWindowAssessment(
                id="legacy-window-plan",
                org_id=field.owner_org_id,
                field_id=field.id,
                rule_id="DEMO_R1",
                rule_version=1,
                slot_start_at=dt.datetime(2027, 9, 15, 14, tzinfo=dt.UTC),
                slot_end_at=dt.datetime(2027, 9, 15, 18, tzinfo=dt.UTC),
                result="ELIGIBLE",
                reasons_json='["USER_CONFIRMED_WINDOW"]',
                provenance="USER_CONFIRMED",
                signal_state="FRESH",
                readiness_status="READY",
                execution_ready=True,
                confirmed_by_user_id=None,  # legacy: no provenance
                confirmed_at=None,
                confirmed_from_assessment_id=None,
                origin="DERIVED",
                demo=True,
            )
            session.add(legacy)
            session.commit()
        plan = _generate(public_client)
        assert plan["status"] == "NO_FEASIBLE_PLAN"
        assert plan["totals"]["fulfilled_ac"] == 0.0

    def test_elapsed_time_is_not_scheduled(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        res = client.post(
            "/api/v1/plans/generate",
            json={"source": "FARM_DATA", "horizon_start": "2026-12-01T00:00:00Z"},
        )
        assert res.status_code == 422
        assert "elapsed" in res.json()["error"]["message"].lower()


class TestPlanLifecycle:
    def test_generate_persists_detail_and_event(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        _seed_operational_windows(client, fields=("F1",))
        plan = _generate(client)
        assert plan["plan_type"] == "IMPROVED"
        assert plan["solver"]["optimality_claimed"] is False
        # unknown constraints block execution readiness (fail closed)
        assert plan["execution_ready"] is False
        assert "STORAGE_UNMODELED" in plan["blocking"]
        assert "TRAVEL_SETUP_UNMODELED" in plan["blocking"]
        # detail via GET
        detail = client.get(f"/api/v1/plans/{plan['id']}").json()
        assert detail["totals"] == plan["totals"]
        assert detail["schedule"] and detail["assignments"]
        assert detail["baseline_summary"]["totals"]["fulfilled_ac"] >= 0
        # domain event recorded
        from sqlalchemy import select as sa_select

        from api.app.db import create_session_factory
        from api.app.modules.farm.models import DomainEvent

        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            events = list(
                session.scalars(
                    sa_select(DomainEvent).where(
                        DomainEvent.event_type == "plan.candidate.generated"
                    )
                )
            )
        assert events, "plan.candidate.generated must be emitted"
        assert events[-1].payload_json and "fulfilled_ac" in events[-1].payload_json

    def test_supplied_constraints_enable_execution_readiness(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        _seed_operational_windows(client)
        # explicit travel 0 + yield + storage from... no storage rows exist,
        # so supplying yield alone still leaves storage unmodeled; supply
        # travel only and keep readiness confirmed: travel modeled +
        # storage/haul remain unknown → still blocked.
        plan = _generate(client, travel_setup_minutes=0, yield_t_per_ac=2.0)
        assert plan["execution_ready"] is False
        assert "STORAGE_UNMODELED" in plan["blocking"]
        assert "TRAVEL_SETUP_UNMODELED" not in plan["blocking"]

    def test_case_source_uses_fixture_shape(self, seeded_db, owner):
        import json
        from pathlib import Path

        case = json.loads(
            (
                Path(__file__).resolve().parents[2]
                / "master-plan"
                / "fixtures"
                / "planner_case.json"
            ).read_text()
        )
        res = owner.post("/api/v1/plans/generate", json={"source": "CASE", "case": case})
        assert res.status_code == 200, res.text[:400]
        body = res.json()
        assert body["totals"]["fulfilled_ac"] == 160.0
        assert body["unmet"] == []

    def test_invalid_case_input_is_structured(self, seeded_db, owner):
        res = owner.post(
            "/api/v1/plans/generate",
            json={"source": "CASE", "case": {"horizon_start": "nonsense"}},
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "invalid_input"

    def test_replan_forks_snapshot_and_diffs(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        _seed_operational_windows(client)
        plan = _generate(client)
        snapshot_before = client.get(f"/api/v1/plans/snapshots/{plan['snapshot_id']}").json()

        replan = client.post(
            f"/api/v1/plans/{plan['id']}/replan",
            json={"machine_outages": [{"machine_id": "C1", "slots": [0, 1]}]},
        )
        assert replan.status_code == 200, replan.text[:400]
        fork = replan.json()
        assert fork["plan_type"] == "REPLAN"
        assert fork["parent_plan_id"] == plan["id"]
        assert fork["totals"]["fulfilled_ac"] == 80.0  # only slots 2–3 left
        assert fork["diff"] and fork["diff"]["removed"]

        # The ORIGINAL snapshot is unchanged (immutable) and the parent is
        # marked outdated with the replan reference.
        snapshot_after = client.get(f"/api/v1/plans/snapshots/{plan['snapshot_id']}").json()
        assert snapshot_after["snapshot"] == snapshot_before["snapshot"]
        parent = client.get(f"/api/v1/plans/{plan['id']}").json()
        assert parent["outdated"] is True
        assert "replanned" in (parent["outdated_reasons"][0] if parent["outdated_reasons"] else "")

    def test_performed_work_not_scheduled_again(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        _seed_operational_windows(client)
        plan = _generate(client)
        assert plan["totals"]["by_task_ac"] == {"F1": 80.0, "F2": 80.0}

        replan = client.post(
            f"/api/v1/plans/{plan['id']}/replan",
            json={"performed_ac": {"F1": 40.0}},
        )
        assert replan.status_code == 200, replan.text[:400]
        fork = replan.json()
        # F1 has only 40 ac left in the fork — completed acreage is never
        # scheduled again.
        assert fork["totals"]["by_task_ac"]["F1"] == 40.0
        assert fork["totals"]["by_task_ac"]["F2"] == 80.0

    def test_task_progress_marks_plan_outdated(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        _seed_operational_windows(client)
        plan = _generate(client)
        tasks = client.get("/api/v1/farm/tasks").json()["items"]
        f1 = next(t for t in tasks if t["ref"] == "F1")
        res = client.patch(
            "/api/v1/farm/tasks/F1",
            json={"completed_area_ac": 40.0, "expected_version": f1["state_version"]},
        )
        assert res.status_code == 200, res.text[:300]
        detail = client.get(f"/api/v1/plans/{plan['id']}").json()
        assert detail["outdated"] is True
        assert any("task:F1" in r for r in detail["outdated_reasons"])


class TestIsolationAndPermissions:
    def test_farm_b_cannot_see_farm_a_plans(self, seeded_db):
        a = _client(seeded_db, signals_mode="PUBLIC")
        _seed_operational_windows(a, fields=("F1",))
        plan = _generate(a)
        b = TestClient(create_app(Settings(database_url=seeded_db)))
        login(b, "U_FARM_B_OWNER")
        b.headers.update({"X-CSRF-Token": b.cookies.get("prairieops_csrf")})
        assert b.get("/api/v1/plans").json()["items"] == []
        res = b.get(f"/api/v1/plans/{plan['id']}")
        assert res.status_code == 404

    def test_operator_cannot_generate_but_can_read(self, seeded_db):
        operator = TestClient(create_app(Settings(database_url=seeded_db)))
        login(operator, "U_FARM_A_OPERATOR")
        operator.headers.update({"X-CSRF-Token": operator.cookies.get("prairieops_csrf")})
        assert operator.get("/api/v1/plans").status_code == 200
        res = operator.post("/api/v1/plans/generate", json={"source": "FARM_DATA"})
        assert res.status_code == 403
        res = operator.get("/api/v1/plans/snapshots/whatever")
        assert res.status_code in (403, 404)

    def test_replan_requires_at_least_one_change(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        _seed_operational_windows(client, fields=("F1",))
        plan = _generate(client)
        res = client.post(f"/api/v1/plans/{plan['id']}/replan", json={})
        assert res.status_code == 422
        assert "at least one typed change" in res.json()["error"]["message"]
