"""P04 review-01 integration regressions (Tasks 1–4): live availability
and disruptions through the real P02 APIs, P03 rule compatibility,
honest storage/transport interpretation, and the full freshness/replan
lifecycle with the controlled clock.
"""

import datetime as dt

import pytest
from conftest import login
from fastapi.testclient import TestClient
from sqlalchemy import select as sa_select

from api.app import clock
from api.app.config import Settings
from api.app.db import create_session_factory
from api.app.main import create_app
from api.app.modules.farm.models import WorkTask

HORIZON_START = "2027-09-15T14:00:00Z"
HORIZON_END = "2027-09-15T18:00:00Z"


@pytest.fixture()
def owner(seeded_db):
    client = TestClient(create_app(Settings(database_url=seeded_db, signals_mode="PUBLIC")))
    login(client, "U_FARM_A_OWNER")
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    yield client
    clock.clear()


def _ingest_public_signal(client) -> None:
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


def _confirm_windows(client, fields=("F1", "F2"), rule_id=None, operation=None):
    """Ingest once, set readiness and evaluate for each field, then
    confirm every fresh eligible candidate (the honest operational flow)."""
    _ingest_public_signal(client)
    for field_ref in fields:
        ready = client.post(
            "/api/v1/signals/readiness", json={"field_ref": field_ref, "status": "READY"}
        )
        assert ready.status_code == 200, ready.text[:300]
        body = {
            "field_ref": field_ref,
            "window_start": HORIZON_START,
            "window_end": HORIZON_END,
            "slot_minutes": 60,
        }
        if rule_id:
            body["rule_id"] = rule_id
        if operation:
            body["operation"] = operation
        ev = client.post("/api/v1/signals/windows/evaluate", json=body)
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


def _replace_availability(client, resource_type: str, ref: str, intervals: list[dict]) -> None:
    """P02 refuses overlapping intervals for one resource ("adjust the
    bounds or remove the old one first") — the honest outage flow removes
    the old interval, then posts the replacement pieces."""
    rows = client.get("/api/v1/farm/availability").json()["items"]
    for row in rows:
        if row["resource_type"] == resource_type and row["resource_ref"] == ref:
            res = client.delete(f"/api/v1/farm/availability/{row['id']}")
            assert res.status_code == 200, res.text[:200]
    for interval in intervals:
        res = client.post(
            "/api/v1/farm/availability",
            json={"resource_type": resource_type, "resource_ref": ref, **interval},
        )
        assert res.status_code == 200, res.text[:300]


def _generate(client, **overrides):
    res = client.post("/api/v1/plans/generate", json={"source": "FARM_DATA", **overrides})
    assert res.status_code == 200, res.text[:400]
    return res.json()


def _detail(client, plan_id):
    res = client.get(f"/api/v1/plans/{plan_id}")
    assert res.status_code == 200, res.text[:300]
    return res.json()


class TestReview01LiveAvailability:
    """Task 1: real P02 availability/outage records produce canonical
    disruptions; the API never 500s; unavailable machines/operators are
    never booked; partial overlap is conservative."""

    def test_machine_outage_record_respected_and_canonical(self, seeded_db, owner):
        _confirm_windows(owner)
        _replace_availability(
            owner,
            "MACHINE",
            "C1",
            [
                {"start_at": "2027-09-15T14:00:00Z", "end_at": "2027-09-15T15:00:00Z"},
                {
                    "start_at": "2027-09-15T15:00:00Z",
                    "end_at": "2027-09-15T17:00:00Z",
                    "status": "UNAVAILABLE",
                    "cause": "hydraulic failure",
                },
                {"start_at": "2027-09-15T17:00:00Z", "end_at": "2027-09-15T18:00:00Z"},
            ],
        )
        plan = _generate(owner)
        assert plan["status"] == "PARTIAL"
        assert plan["totals"]["fulfilled_ac"] == 80.0
        # no work during the outage (slots 1–2)
        assert not [a for a in plan["assignments"] if a["slot"] in (1, 2)]
        # the snapshot preserves the cause and resource reference with the
        # canonical `slots` list structure
        snapshot = owner.get(f"/api/v1/plans/snapshots/{plan['snapshot_id']}").json()["snapshot"]
        outage = [d for d in snapshot["disruptions"] if d.get("ref") == "C1"]
        assert outage, snapshot["disruptions"]
        assert outage[0]["resource_type"] == "MACHINE"
        assert outage[0]["slots"] == [1, 2]
        assert outage[0]["cause"] == "hydraulic failure"

    def test_operator_unavailability_record_respected(self, seeded_db, owner):
        _confirm_windows(owner)
        _replace_availability(
            owner,
            "OPERATOR",
            "O1",
            [
                {"start_at": "2027-09-15T14:00:00Z", "end_at": "2027-09-15T15:00:00Z"},
                {
                    "start_at": "2027-09-15T15:00:00Z",
                    "end_at": "2027-09-15T17:00:00Z",
                    "status": "UNAVAILABLE",
                    "cause": "sick leave",
                },
                {"start_at": "2027-09-15T17:00:00Z", "end_at": "2027-09-15T18:00:00Z"},
            ],
        )
        plan = _generate(owner)
        # O1 is the only operator: slots 1–2 (outage) are gone.
        assert plan["totals"]["fulfilled_ac"] == 80.0
        assert not [a for a in plan["assignments"] if a["slot"] in (1, 2)]

    def test_partial_interval_overlap_excludes_slot_conservatively(self, seeded_db, owner):
        _confirm_windows(owner)
        # A 90-minute AVAILABLE interval fully covers slot 0 but only
        # HALF of slot 1 — the partially covered slot is excluded
        # (conservative: a slot counts as available only when fully
        # covered by an AVAILABLE interval).
        _replace_availability(
            owner,
            "MACHINE",
            "C1",
            [{"start_at": "2027-09-15T14:00:00Z", "end_at": "2027-09-15T15:30:00Z"}],
        )
        _replace_availability(
            owner,
            "OPERATOR",
            "O1",
            [{"start_at": "2027-09-15T14:00:00Z", "end_at": "2027-09-15T18:00:00Z"}],
        )
        plan = _generate(owner)
        assert plan["totals"]["fulfilled_ac"] == 40.0  # only slot 0
        assert not [a for a in plan["assignments"] if a["slot"] == 1]
        assert plan["verification"]["verified"] is True

    def test_default_horizon_without_future_availability(self, seeded_db, owner):
        # No windows yet: the plan is still generated (honest no-work),
        # proving the default start works with no availability intervals
        # in the org… the seeded availability IS in the future, so the
        # default horizon covers it; here we assert no 500 and honest state.
        plan = _generate(owner)
        assert plan["status"] == "NO_FEASIBLE_PLAN"
        assert plan["horizon"]["start"].startswith("2027-09-15T14:00")


class TestReview01P03RuleCompatibility:
    """Task 3: windows authorize only compatible tasks — same operation,
    applicable crop, current-active rule version, live field and readiness."""

    def test_other_operation_window_does_not_authorize_harvest(self, seeded_db, owner):
        rule = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "SPRAY_R1",
                "version": 1,
                "operation": "SPRAY",
                "crop_codes": ["*"],
                "conditions": {"max_precip_probability": 0.3},
                "validation_status": "ILLUSTRATIVE_DEMO",
            },
        )
        assert rule.status_code == 200, rule.text[:300]
        # Confirm SPRAY windows on F1 (the field is ready, rule matches).
        _confirm_windows(owner, fields=("F1",), rule_id="SPRAY_R1", operation="SPRAY")
        windows = owner.get("/api/v1/signals/windows").json()["items"]
        confirmed_spray = [
            w for w in windows if w["provenance"] == "USER_CONFIRMED" and w["field_ref"] == "F1"
        ]
        assert confirmed_spray
        # The HARVEST tasks gain no scheduling permission from them.
        plan = _generate(owner)
        assert plan["status"] == "NO_FEASIBLE_PLAN"
        assert all("NO_ELIGIBLE_WINDOW" in u["reasons"] for u in plan["unmet"])

    def test_superseded_rule_version_does_not_authorize(self, seeded_db, owner):
        _confirm_windows(owner)  # windows rest on DEMO_R1 v1
        # Publish DEMO_R1 v2: v1 is superseded — its confirmed windows no
        # longer authorize HARVEST work.
        rule = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "DEMO_R1",
                "version": 2,
                "operation": "HARVEST",
                "crop_codes": ["*"],
                "conditions": {"max_precip_probability": 0.25},
                "validation_status": "ILLUSTRATIVE_DEMO",
            },
        )
        assert rule.status_code == 200, rule.text[:300]
        plan = _generate(owner)
        assert plan["status"] == "NO_FEASIBLE_PLAN"

    def test_crop_applicability_respected(self, seeded_db, owner):
        # A WHEAT-only rule: F1 (WHEAT) authorized, F2 (CANOLA) not.
        owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "WHEAT_R1",
                "version": 1,
                "operation": "HARVEST",
                "crop_codes": ["WHEAT"],
                "conditions": {"max_precip_probability": 0.3},
                "validation_status": "ILLUSTRATIVE_DEMO",
            },
        )
        _confirm_windows(owner, fields=("F1",), rule_id="WHEAT_R1")
        # The signals layer honestly refuses to evaluate a WHEAT rule on
        # the CANOLA field — no window can even be created.
        ready = owner.post("/api/v1/signals/readiness", json={"field_ref": "F2", "status": "READY"})
        assert ready.status_code == 200
        refused = owner.post(
            "/api/v1/signals/windows/evaluate",
            json={
                "field_ref": "F2",
                "rule_id": "WHEAT_R1",
                "window_start": HORIZON_START,
                "window_end": HORIZON_END,
                "slot_minutes": 60,
            },
        )
        assert refused.status_code == 422
        assert refused.json()["error"]["code"] == "rule_not_applicable"
        plan = _generate(owner)
        assert plan["totals"]["by_task_ac"]["F1"] == 80.0
        assert plan["totals"]["by_task_ac"]["F2"] == 0.0
        f2 = next(u for u in plan["unmet"] if u["task_id"] == "F2")
        assert "NO_ELIGIBLE_WINDOW" in f2["reasons"]

    def test_archived_field_skipped_transparently(self, seeded_db, owner):
        _confirm_windows(owner, fields=("F1",))
        fields = owner.get("/api/v1/farm/fields").json()["items"]
        f2 = next(f for f in fields if f["ref"] == "F2")
        # P02 honestly refuses to archive a field with open work
        # (deletion-history guard) — the guard itself is asserted first.
        res = owner.patch(
            "/api/v1/farm/fields/F2",
            json={"state": "ARCHIVED", "expected_version": f2["state_version"]},
        )
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "field_has_open_work"
        # A legacy/archived field (pre-guard data) is skipped transparently.
        from api.app.modules.farm.models import Field as FarmField

        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            field = session.scalar(sa_select(FarmField).where(FarmField.ref == "F2"))
            field.state = "ARCHIVED"
            session.commit()
        plan = _generate(owner)
        assert plan["totals"]["by_task_ac"]["F1"] == 80.0
        # F2's task is skipped with a named reason, not silently dropped.
        assert {"task_id": "F2", "reason": "FIELD_ARCHIVED"} in plan["skipped_tasks"]

    def test_unknown_readiness_never_defaults_to_ready(self, seeded_db, owner):
        _confirm_windows(owner, fields=("F1",))
        # Directly set the task readiness to UNKNOWN (the API does not
        # expose readiness on task PATCH — it is an internal snapshot).
        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            task = session.scalar(sa_select(WorkTask).where(WorkTask.ref == "F1"))
            task.readiness = "UNKNOWN"
            session.commit()
        plan = _generate(owner)
        assert plan["totals"]["by_task_ac"]["F1"] == 0.0
        f1 = next(u for u in plan["unmet"] if u["task_id"] == "F1")
        assert "READINESS_NOT_CONFIRMED" in f1["reasons"]

    def test_case_scenario_is_verified_but_never_operationally_ready(self, seeded_db, owner):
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
        # A FULLY specified case: all constraints modeled.
        case["constraints"] = {
            "travel_setup_minutes": 0,
            "yield_t_per_ac": 2.0,
            "storage_capacity_tonnes": 500,
            "haul_capacity_tonnes_per_slot": 500,
        }
        res = owner.post("/api/v1/plans/generate", json={"source": "CASE", "case": case})
        assert res.status_code == 200, res.text[:300]
        body = res.json()
        assert body["verification"]["verified"] is True
        assert body["status"] == "OK"
        # Mathematical feasibility ≠ operational readiness.
        assert body["execution_ready"] is False
        assert "CASE_SCENARIO_NOT_OPERATIONAL" in body["blocking"]


class TestReview01StorageInterpretation:
    """Task 3: nominal storage tonnage is an explicit assumption; vehicle
    capacity is not silently per-slot throughput."""

    def test_storage_modeled_with_explicit_assumption(self, seeded_db, owner):
        _confirm_windows(owner)
        storage = owner.post(
            "/api/v1/farm/storage",
            json={"ref": "BIN1", "kind": "STORAGE", "name": "Grain bin", "capacity_tonnes": 320},
        )
        assert storage.status_code == 200, storage.text[:300]
        plan = _generate(owner, yield_t_per_ac=2.0)
        # 320 t / 2 t per ac = 160 ac — the full plan fits, and the
        # interpretation is recorded as an explicit assumption.
        assert plan["totals"]["fulfilled_ac"] == 160.0
        assert "nominal" in str(plan["assumptions"].get("storage_interpretation", ""))
        assert "STORAGE_UNMODELED" not in plan["unknowns"]

    def test_transport_capacity_is_not_haul_throughput(self, seeded_db, owner):
        _confirm_windows(owner)
        transport = owner.post(
            "/api/v1/farm/storage",
            json={
                "ref": "TRUCK1",
                "kind": "TRANSPORT",
                "name": "Haul truck",
                "capacity_tonnes": 50,
            },
        )
        assert transport.status_code == 200, transport.text[:300]
        plan = _generate(owner, yield_t_per_ac=2.0)
        # Vehicle tonnage must NOT become per-slot haul throughput: the
        # constraint stays unmodeled with the honest interpretation.
        assert "HAUL_UNMODELED" in plan["blocking"]
        assert "not per-slot throughput" in str(plan["assumptions"].get("haul_interpretation", ""))

    def test_storage_without_yield_stays_unmodeled(self, seeded_db, owner):
        _confirm_windows(owner)
        owner.post(
            "/api/v1/farm/storage",
            json={"ref": "BIN1", "kind": "STORAGE", "name": "Grain bin", "capacity_tonnes": 320},
        )
        plan = _generate(owner)  # no yield supplied
        assert "STORAGE_UNMODELED" in plan["blocking"]


class TestReview01FreshnessAndReplan:
    """Task 4: the full 10-step replan regression with the controlled
    clock — live reconciliation, no double subtraction, elapsed slots,
    immutability and honest freshness."""

    def test_full_replan_lifecycle(self, seeded_db, owner):
        # 1. A 160-acre plan over the seeded 4-hour horizon.
        _confirm_windows(owner)
        plan = _generate(owner)
        assert plan["totals"]["fulfilled_ac"] == 160.0
        original_snapshot = owner.get(f"/api/v1/plans/snapshots/{plan['snapshot_id']}").json()

        # 2. Record 40 ac of actual completed work through P02.
        tasks = owner.get("/api/v1/farm/tasks").json()["items"]
        f1 = next(t for t in tasks if t["ref"] == "F1")
        progress = owner.patch(
            "/api/v1/farm/tasks/F1",
            json={"completed_area_ac": 40.0, "expected_version": f1["state_version"]},
        )
        assert progress.status_code == 200, progress.text[:300]

        # 3. A real availability change: C1 unavailable in slots 2–3
        # (delete the old interval, then post the honest replacement).
        _replace_availability(
            owner,
            "MACHINE",
            "C1",
            [
                {"start_at": "2027-09-15T14:00:00Z", "end_at": "2027-09-15T16:00:00Z"},
                {
                    "start_at": "2027-09-15T16:00:00Z",
                    "end_at": "2027-09-15T18:00:00Z",
                    "status": "UNAVAILABLE",
                    "cause": "planned service",
                },
            ],
        )

        # 4. Advance the controlled clock so slot 0 has elapsed. The
        # 2026-issued session legitimately expires at 2027 — sign in again
        # against the advanced clock (issued_at follows the injected now).
        clock.set_now(dt.datetime(2027, 9, 15, 15, 30, tzinfo=dt.UTC))
        login(owner, "U_FARM_A_OWNER")
        owner.headers.update({"X-CSRF-Token": owner.cookies.get("prairieops_csrf")})

        # The parent plan is honestly outdated: the recorded work, the
        # availability change and the elapsed slot are all detected.
        stale = _detail(owner, plan["id"])
        assert stale["outdated"] is True
        reasons = " ".join(stale["outdated_reasons"])
        assert "task:F1" in reasons
        assert "planning_inputs_changed" in reasons
        assert "elapsed_scheduled_slots" in reasons
        # Outdated plans never report unqualified execution readiness.
        assert stale["execution_ready"] is False

        # 5. Replan with the SAME performed acreage the user recorded in
        # P02 (the no-double-subtraction contract).
        replan = owner.post(
            f"/api/v1/plans/{plan['id']}/replan",
            json={"performed_ac": {"F1": 40.0}},
        )
        assert replan.status_code == 200, replan.text[:400]
        candidate = replan.json()

        # 6. Completed acreage and elapsed/STARTED slots are not
        # rescheduled: F1 has 40 ac left; slot 0 is elapsed, slot 1 has
        # STARTED (pre-merge Maintenance A: a started slot is never
        # schedulable at full capacity) and slots 2–3 are the outage —
        # nothing remains schedulable, which is the honest result.
        assert candidate["totals"]["by_task_ac"]["F1"] == 0.0
        used_slots = {a["slot"] for a in candidate["assignments"]}
        assert used_slots == set()
        assert candidate["totals"]["fulfilled_ac"] == 0.0
        assert candidate["status"] == "NO_FEASIBLE_PLAN"
        f1_unmet = next(u for u in candidate["unmet"] if u["task_id"] == "F1")
        assert f1_unmet["unmet_ac"] == 40.0

        # 7. The live outage is respected: no work in slots 2–3 (and none
        # in the elapsed/started slots 0–1 — see used_slots above).
        assert not (used_slots & {2, 3})

        # 8. The original snapshot is byte-identical.
        after = owner.get(f"/api/v1/plans/snapshots/{plan['snapshot_id']}").json()
        assert after == original_snapshot

        # 9. The new plan's freshness and readiness are honest.
        fresh = _detail(owner, candidate["id"])
        assert fresh["outdated"] is False
        assert fresh["execution_ready"] is False  # unknowns still block
        assert "STORAGE_UNMODELED" in fresh["blocking"]
        assert fresh["status"] == "NO_FEASIBLE_PLAN"

        # 10. Repeating the SAME replan never subtracts the recorded work
        # twice: the 40 ac are already in P02, nothing more comes off.
        repeat = owner.post(
            f"/api/v1/plans/{plan['id']}/replan",
            json={"performed_ac": {"F1": 40.0}},
        )
        assert repeat.status_code == 200, repeat.text[:400]
        # F1's REMAINING work stays 40 ac (80 − 40 recorded − 0 rescheduled)
        # — the recorded acreage is never subtracted a second time.
        repeat_f1 = next(u for u in repeat.json()["unmet"] if u["task_id"] == "F1")
        assert repeat_f1["unmet_ac"] == 40.0
        assert repeat.json()["totals"]["unmet_ac"] == 120.0

    def test_scenario_changes_block_operational_readiness(self, seeded_db, owner):
        _confirm_windows(owner)
        plan = _generate(owner)
        replan = owner.post(
            f"/api/v1/plans/{plan['id']}/replan",
            json={
                "readiness_changes": [{"task_id": "F1", "readiness": "READY"}],
                "window_changes": [{"task_id": "F1", "eligible_slots": [0, 1, 2, 3]}],
            },
        )
        assert replan.status_code == 200, replan.text[:400]
        candidate = replan.json()
        # Hypothetical changes stay possible for what-if analysis but can
        # never become an operationally ready plan.
        assert candidate["execution_ready"] is False
        assert any("HYPOTHETICAL_CHANGES_APPLIED" in b for b in candidate["blocking"])

    def test_case_replan_keeps_fork_semantics(self, seeded_db, owner):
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
        base = owner.post("/api/v1/plans/generate", json={"source": "CASE", "case": case})
        assert base.status_code == 200, base.text[:300]
        plan = base.json()
        # CASE replan: pure fork of the immutable scenario — the outage
        # variant produces 80 ac exactly like the reference fixture.
        replan = owner.post(
            f"/api/v1/plans/{plan['id']}/replan",
            json={"machine_outages": [{"machine_id": "C1", "slots": [1, 2]}]},
        )
        assert replan.status_code == 200, replan.text[:400]
        fork = replan.json()
        assert fork["plan_type"] == "REPLAN"
        assert fork["totals"]["fulfilled_ac"] == 80.0
        assert fork["totals"]["by_task_ac"] == {"F1": 40.0, "F2": 40.0}
