"""P02-T01 integration: farm twin CRUD — seasons, fields, resources, tasks.

Every value round-trips with its unit; version guards, archive history
guards, availability overlap reconciliation and no-over-completion rules are
exercised against real handlers and the seeded demo database.
"""

import json

from conftest import login

from api.app.db import create_session_factory

# A rectangle away from the demo fields, ~95 acres, so ordinary creates do
# not trip the same-season overlap gate.
FRESH_GEOMETRY = {
    "type": "Polygon",
    "coordinates": [
        [
            [-106.60, 51.95],
            [-106.59, 51.95],
            [-106.59, 51.955],
            [-106.60, 51.955],
            [-106.60, 51.95],
        ]
    ],
}


def _as(client, ref):
    """Re-login and arm the client with the fresh CSRF header, so every
    mutation in the test file carries it automatically."""
    login(client, ref)
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    return client


def _field_body(**overrides):
    body = {
        "ref": "FX1",
        "name": "Twin Test Field",
        "crop_code": "WHEAT",
        "season_ref": "SEASON_2027",
        "declared_area_ac": 95.0,
        "geometry": FRESH_GEOMETRY,
    }
    body.update(overrides)
    return body


def _domain_events(db_url, org_ref=None):
    from sqlalchemy import select

    from api.app.modules.farm.models import DomainEvent as DE
    from api.app.modules.governance.models import Organization

    factory = create_session_factory(database_url=db_url)
    with factory() as session:
        query = select(DE).order_by(DE.occurred_at)
        if org_ref:
            org = session.scalar(select(Organization).where(Organization.ref == org_ref))
            query = query.where(DE.org_id == org.id)
        return [
            {"type": e.event_type, "ref": e.resource_ref, "payload": json.loads(e.payload_json)}
            for e in session.scalars(query)
        ]


class TestSeasons:
    def test_create_and_list_seasons(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/seasons",
            json={
                "ref": "SEASON_2028",
                "year": 2028,
                "start_at": "2028-05-01T00:00:00+00:00",
                "end_at": "2028-10-31T00:00:00+00:00",
            },
        )
        assert res.status_code == 200, res.text[:300]
        assert res.json()["scope"] == "OWN"

        listing = client.get("/api/v1/farm/seasons").json()["items"]
        by_ref = {s["ref"]: s for s in listing}
        assert by_ref["SEASON_2027"]["scope"] == "SHARED_DEMO"
        assert by_ref["SEASON_2027"]["field_count"] == 2
        assert by_ref["SEASON_2028"]["field_count"] == 0

    def test_duplicate_season_ref_conflicts(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post("/api/v1/farm/seasons", json={"ref": "SEASON_2027", "year": 2027})
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "duplicate_ref"

    def test_season_end_before_start_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/seasons",
            json={
                "ref": "SEASON_2029",
                "year": 2029,
                "start_at": "2029-10-01T00:00:00+00:00",
                "end_at": "2029-05-01T00:00:00+00:00",
            },
        )
        assert res.status_code == 422
        assert res.json()["error"]["details"] == {"end_at": "end_before_start"}


class TestFieldCrud:
    def test_field_create_and_reload_round_trip(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post("/api/v1/farm/fields", json=_field_body())
        assert res.status_code == 200, res.text[:400]
        created = res.json()
        assert created["declared_area_ac"] == 95.0
        assert created["state"] == "ACTIVE"
        assert created["state_version"] == 1
        detail = created["area_detail"]
        assert detail is not None
        # Units round trip: acres, not degrees squared.
        assert 90.0 < detail["computed_area_ac"] < 100.0
        assert detail["difference_pct"] <= detail["tolerance_pct"]
        assert detail["status"] == "WITHIN_TOLERANCE"

        listing = client.get("/api/v1/farm/fields").json()
        by_ref = {f["ref"]: f for f in listing["items"]}
        assert by_ref["FX1"]["name"] == "Twin Test Field"
        assert by_ref["FX1"]["geometry"]["type"] == "Polygon"
        # Reload from the detail endpoint too (by id and by ref):
        for key in (created["id"], "FX1"):
            detail_res = client.get(f"/api/v1/farm/fields/{key}")
            assert detail_res.status_code == 200
            assert detail_res.json()["ref"] == "FX1"

    def test_field_update_with_version_guard(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        created = client.post("/api/v1/farm/fields", json=_field_body()).json()

        stale = client.patch(
            f"/api/v1/farm/fields/{created['id']}",
            json={"name": "Renamed", "expected_version": 1},
        )
        assert stale.status_code == 200
        assert stale.json()["state_version"] == 2
        assert stale.json()["name"] == "Renamed"

        conflict = client.patch(
            f"/api/v1/farm/fields/{created['id']}",
            json={"name": "Stale", "expected_version": 1},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "stale_version"

    def test_unknown_season_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post("/api/v1/farm/fields", json=_field_body(season_ref="SEASON_2099"))
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "unknown_season"

    def test_duplicate_field_ref_conflicts(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post("/api/v1/farm/fields", json=_field_body(ref="F1"))
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "duplicate_ref"


class TestReadiness:
    def test_record_and_list_readiness(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/fields/F1/readiness",
            json={"status": "READY", "moisture_pct": 14.5, "notes": "Sample morning check"},
        )
        assert res.status_code == 200, res.text[:300]
        assert res.json()["status"] == "READY"
        assert res.json()["moisture_pct"] == 14.5
        assert res.json()["source"] == "USER_CONFIRMED"

        listing = client.get("/api/v1/farm/fields/F1/readiness").json()["items"]
        assert len(listing) == 1
        field_detail = client.get("/api/v1/farm/fields/F1").json()
        assert field_detail["readiness"]["status"] == "READY"

    def test_invalid_readiness_status_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post("/api/v1/farm/fields/F1/readiness", json={"status": "MAYBE"})
        assert res.status_code == 422

    def test_moisture_out_of_range_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/fields/F1/readiness",
            json={"status": "READY", "moisture_pct": 120.0},
        )
        assert res.status_code == 422


class TestResources:
    def test_machine_crud_round_trip(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/machines",
            json={
                "ref": "M9",
                "name": "Test Swather",
                "equipment_type": "SWATHER",
                "capabilities": ["HARVEST", "MOW"],
                "rate_ac_per_h": 25.5,
            },
        )
        assert res.status_code == 200, res.text[:300]
        machine = res.json()
        assert machine["rate_ac_per_h"] == 25.5
        assert machine["rate_unit"] == "ac/h"
        assert machine["capabilities"] == ["HARVEST", "MOW"]

        updated = client.patch(
            "/api/v1/farm/machines/M9",
            json={"status": "INACTIVE", "expected_version": 1},
        )
        assert updated.status_code == 200
        assert updated.json()["status"] == "INACTIVE"
        assert updated.json()["state_version"] == 2

    def test_negative_rate_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/machines",
            json={
                "ref": "MBAD",
                "name": "Bad Rate",
                "equipment_type": "COMBINE",
                "capabilities": ["HARVEST"],
                "rate_ac_per_h": -5,
            },
        )
        assert res.status_code == 422

    def test_operator_hours_limit_enforced(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/operators",
            json={
                "ref": "OP9",
                "name": "Test Operator",
                "capabilities": ["HARVEST"],
                "max_scheduled_hours": 30,
            },
        )
        assert res.status_code == 422
        ok = client.post(
            "/api/v1/farm/operators",
            json={
                "ref": "OP9",
                "name": "Test Operator",
                "capabilities": ["HARVEST"],
                "max_scheduled_hours": 10,
            },
        )
        assert ok.status_code == 200
        assert ok.json()["max_scheduled_hours"] == 10

    def test_storage_crud(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/storage",
            json={
                "ref": "BIN1",
                "kind": "STORAGE",
                "name": "Demo Grain Bin",
                "capacity_tonnes": 250.0,
                "assumptions": "Synthetic capacity for the twin demo.",
            },
        )
        assert res.status_code == 200, res.text[:300]
        assert res.json()["capacity_tonnes"] == 250.0
        assert res.json()["capacity_unit"] == "t"

    def test_availability_overlap_reconciled_explicitly(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        first = client.post(
            "/api/v1/farm/availability",
            json={
                "resource_type": "MACHINE",
                "resource_ref": "C1",
                "start_at": "2027-09-15T14:00:00+00:00",
                "end_at": "2027-09-15T18:00:00+00:00",
                "status": "UNAVAILABLE",
                "cause": "Seeded interval exists",
            },
        )
        assert first.status_code == 409  # seeded interval already covers it
        assert first.json()["error"]["code"] == "interval_overlap"

        # A non-overlapping interval is accepted and reloads:
        added = client.post(
            "/api/v1/farm/availability",
            json={
                "resource_type": "MACHINE",
                "resource_ref": "C1",
                "start_at": "2027-09-16T14:00:00+00:00",
                "end_at": "2027-09-16T18:00:00+00:00",
            },
        )
        assert added.status_code == 200, added.text[:300]
        intervals = client.get(
            "/api/v1/farm/availability?resource_type=MACHINE&resource_ref=C1"
        ).json()["items"]
        assert len(intervals) == 2

    def test_availability_requires_owned_resource(self, seeded_client):
        client = _as(seeded_client, "U_FARM_B_OWNER")
        res = client.post(
            "/api/v1/farm/availability",
            json={
                "resource_type": "MACHINE",
                "resource_ref": "C1",  # FARM_A's machine
                "start_at": "2027-09-16T14:00:00+00:00",
                "end_at": "2027-09-16T16:00:00+00:00",
            },
        )
        assert res.status_code == 404
        assert res.json()["error"]["code"] == "not_found"

    def test_availability_end_before_start_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/availability",
            json={
                "resource_type": "MACHINE",
                "resource_ref": "C1",
                "start_at": "2027-09-16T18:00:00+00:00",
                "end_at": "2027-09-16T14:00:00+00:00",
            },
        )
        assert res.status_code == 422
        assert res.json()["error"]["details"] == {"end_at": "end_before_start"}


class TestTasks:
    def _create_task(self, client, **overrides):
        body = {
            "ref": "TX1",
            "field_ref": "F1",
            "required_area_ac": 80.0,
            "window_start_at": "2027-09-16T14:00:00+00:00",
            "window_end_at": "2027-09-16T18:00:00+00:00",
            "priority": 2,
        }
        body.update(overrides)
        return client.post("/api/v1/farm/tasks", json=body)

    def test_task_crud_and_completion(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = self._create_task(client)
        assert res.status_code == 200, res.text[:300]
        task = res.json()
        assert task["required_area_ac"] == 80.0
        assert task["remaining_area_ac"] == 80.0
        assert task["area_unit"] == "ac"
        assert task["status"] == "PENDING"

        progress = client.patch(
            "/api/v1/farm/tasks/TX1",
            json={"completed_area_ac": 60.0, "expected_version": 1},
        )
        assert progress.status_code == 200
        assert progress.json()["remaining_area_ac"] == 20.0
        assert progress.json()["status"] == "IN_PROGRESS"

        finish = client.patch(
            "/api/v1/farm/tasks/TX1",
            json={"completed_area_ac": 20.0, "expected_version": 2},
        )
        assert finish.status_code == 200
        assert finish.json()["remaining_area_ac"] == 0.0
        assert finish.json()["status"] == "DONE"

    def test_no_over_completion(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        assert self._create_task(client).status_code == 200
        res = client.patch(
            "/api/v1/farm/tasks/TX1",
            json={"completed_area_ac": 100.0, "expected_version": 1},
        )
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "over_completion"
        # State intact: nothing recorded.
        task = client.get("/api/v1/farm/tasks").json()["items"][0]
        assert task["remaining_area_ac"] == 80.0

    def test_done_requires_zero_remaining(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        assert self._create_task(client).status_code == 200
        res = client.patch("/api/v1/farm/tasks/TX1", json={"status": "DONE", "expected_version": 1})
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "incomplete_task"

    def test_task_window_end_before_start_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = self._create_task(
            client,
            window_start_at="2027-09-16T18:00:00+00:00",
            window_end_at="2027-09-16T14:00:00+00:00",
        )
        assert res.status_code == 422
        assert res.json()["error"]["details"] == {"window_end_at": "end_before_start"}

    def test_task_requires_owned_field(self, seeded_client):
        client = _as(seeded_client, "U_FARM_B_OWNER")
        res = self._create_task(client, field_ref="F1")  # FARM_A's field
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "unknown_field"


class TestArchiveGuard:
    def test_archive_refused_with_open_work(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        # Seeded task on F1 is open → archive must be refused.
        res = client.patch(
            "/api/v1/farm/fields/F1", json={"state": "ARCHIVED", "expected_version": 1}
        )
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "field_has_open_work"

        # Finish the seeded work, then archiving succeeds.
        finish = client.patch(
            "/api/v1/farm/tasks/F1", json={"completed_area_ac": 80.0, "expected_version": 1}
        )
        assert finish.status_code == 200
        res = client.patch(
            "/api/v1/farm/fields/F1", json={"state": "ARCHIVED", "expected_version": 1}
        )
        assert res.status_code == 200
        assert res.json()["state"] == "ARCHIVED"

        active = client.get("/api/v1/farm/fields?state=ACTIVE").json()["items"]
        assert {f["ref"] for f in active} == {"F2"}


class TestPermissionsAndEvents:
    def test_operator_role_cannot_manage(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OPERATOR")
        assert client.get("/api/v1/farm/fields").status_code == 200  # read ok
        res = client.post("/api/v1/farm/fields", json=_field_body())
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "forbidden"

    def test_domain_events_emitted_for_changes(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        client.post("/api/v1/farm/fields", json=_field_body())
        client.post(
            "/api/v1/farm/machines",
            json={
                "ref": "M9",
                "name": "Test Swather",
                "equipment_type": "SWATHER",
                "capabilities": ["HARVEST"],
                "rate_ac_per_h": 25.0,
            },
        )
        client.patch(
            "/api/v1/farm/fields/FX1", json={"name": "Renamed Twin", "expected_version": 1}
        )
        events = _domain_events(seeded_client.app.state.settings.database_url, org_ref="FARM_A")
        types = {(e["type"], e["ref"]) for e in events}
        assert ("farm.field.created", "FX1") in types
        assert ("farm.field.updated", "FX1") in types
        assert ("farm.resource.created", "M9") in types
        # Payloads are minimal typed envelopes with versioned resources:
        updated = next(e for e in events if e["type"] == "farm.field.updated")
        assert "changed" in updated["payload"]

    def test_summary_reflects_twin_state(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        summary = client.get("/api/v1/farm/summary").json()
        assert summary["org_ref"] == "FARM_A"
        assert summary["display_timezone"] == "America/Regina"
        assert summary["acreage"]["declared_total_ac"] == 160.0
        assert summary["acreage"]["area_unit"] == "ac"
        # Seeded fixture deliberately diverges: both fields flagged for review.
        assert summary["acreage"]["review_count"] == 2
        assert summary["assets"]["machines"] == 1
        assert summary["assets"]["operators"] == 1
        assert summary["tasks"]["pending"] == 2
        assert summary["tasks"]["remaining_area_ac"] == 160.0
        assert summary["freshness"]["latest_ingested_at"] is not None
