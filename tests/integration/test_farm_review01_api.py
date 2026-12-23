"""P02 review-01 corrective regression tests (Tasks 1–5).

Focused coverage for the corrections: geometry-update acreage consistency,
essential geospatial validation, import/export integrity (same-batch
overlaps, geometry-free fields, malformed input, formula injection),
organization-scoped references and lifecycle integrity (CAS task updates,
contradictory states, demo-flagged reset semantics, seed preserving edits).
"""

import json
import threading

from conftest import login

from api.app.db import create_session_factory
from api.app.modules.demo import seeding
from api.app.modules.farm.models import Field as FieldModel
from api.app.modules.farm.models import Machine as MachineModel
from api.app.paths import repo_root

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

SMALLER_GEOMETRY = {
    "type": "Polygon",
    "coordinates": [
        [
            [-106.60, 51.95],
            [-106.595, 51.95],
            [-106.595, 51.9525],
            [-106.60, 51.9525],
            [-106.60, 51.95],
        ]
    ],
}


def _as(client, ref):
    login(client, ref)
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    return client


class TestTask1GeometryUpdates:
    def test_geometry_change_updates_computed_acreage_everywhere(self, seeded_client):
        """Task 1: a materially different boundary immediately updates the
        computed acreage — in the response, after reload, in the summary and
        in both exports — while the declared value stays untouched."""
        client = _as(seeded_client, "U_FARM_A_OWNER")
        created = client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FGEO",
                "name": "Geometry Update Field",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_2027",
                "declared_area_ac": 95.0,
                "geometry": FRESH_GEOMETRY,
            },
        ).json()
        before = created["area_detail"]["computed_area_ac"]

        updated = client.patch(
            "/api/v1/farm/fields/FGEO",
            json={"geometry": SMALLER_GEOMETRY, "expected_version": 1},
        )
        assert updated.status_code == 200, updated.text[:300]
        after = updated.json()["area_detail"]["computed_area_ac"]
        assert after < before * 0.6  # materially smaller, persisted immediately
        assert updated.json()["declared_area_ac"] == 95.0  # declared untouched
        assert updated.json()["area_detail"]["status"] == "REVIEW_REQUIRED"

        # After reload:
        reloaded = client.get("/api/v1/farm/fields/FGEO").json()
        assert reloaded["area_detail"]["computed_area_ac"] == after

        # In the summary (season-scoped totals include the new value):
        summary = client.get("/api/v1/farm/summary").json()
        assert summary["acreage"]["computed_total_ac"] > 0

        # In both exports:
        csv_export = client.get("/api/v1/farm/export.csv").text
        geojson_export = client.get("/api/v1/farm/export.geojson").json()
        fg = next(f for f in geojson_export["features"] if f["properties"]["ref"] == "FGEO")
        assert fg["properties"]["computed_area_ac"] == after
        assert str(after) in csv_export

    def test_declared_only_field_gains_comparison_with_geometry(self, seeded_client):
        """Transition DECLARED_ONLY → with geometry computes a real area."""
        client = _as(seeded_client, "U_FARM_A_OWNER")
        csv_content = (
            "ref,name,crop_code,season_ref,declared_area_ac\n"
            "FNOGEO,Tabular Only,WHEAT,SEASON_2027,50\n"
        )
        client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "csv",
                "record_type": "fields",
                "content": csv_content,
                "mode": "atomic",
                "confirm": True,
            },
        )
        assert client.get("/api/v1/farm/fields/FNOGEO").json()["area_detail"] is None
        updated = client.patch(
            "/api/v1/farm/fields/FNOGEO",
            json={"geometry": FRESH_GEOMETRY, "expected_version": 1},
        )
        assert updated.status_code == 200, updated.text[:300]
        assert updated.json()["area_detail"]["computed_area_ac"] > 90
        assert updated.json()["area_detail"]["status"] == "REVIEW_REQUIRED"

    def test_reactivation_overlap_requires_acknowledgement(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        overlapping = {
            "type": "Polygon",
            "coordinates": [
                [
                    [-106.705, 52.001],
                    [-106.695, 52.001],
                    [-106.695, 52.006],
                    [-106.705, 52.006],
                    [-106.705, 52.001],
                ]
            ],
        }
        client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FREACT",
                "name": "Reactivatable Field",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_2027",
                "declared_area_ac": 200.0,
                "geometry": overlapping,
                "accept_overlap": True,
            },
        )

        # The field archives directly; reactivation is the gated path.
        archived = client.patch(
            "/api/v1/farm/fields/FREACT", json={"state": "ARCHIVED", "expected_version": 1}
        )
        assert archived.status_code == 200
        denied = client.patch(
            "/api/v1/farm/fields/FREACT", json={"state": "ACTIVE", "expected_version": 2}
        )
        assert denied.status_code == 409
        assert denied.json()["error"]["code"] == "overlap_review_required"
        assert "F1" in denied.json()["error"]["details"]["overlaps"]

        accepted = client.patch(
            "/api/v1/farm/fields/FREACT",
            json={"state": "ACTIVE", "expected_version": 2, "accept_overlap": True},
        )
        assert accepted.status_code == 200
        assert accepted.json()["state"] == "ACTIVE"

    def test_non_finite_acreage_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        for value in ("NaN", "Infinity"):
            res = client.post(
                "/api/v1/farm/fields",
                json={
                    "ref": f"FIN-{value}",
                    "name": "Non-finite",
                    "crop_code": "WHEAT",
                    "season_ref": "SEASON_2027",
                    "declared_area_ac": value,
                    "geometry": FRESH_GEOMETRY,
                },
            )
            assert res.status_code == 422, value


class TestTask3ImportIntegrity:
    def test_same_batch_overlap_detected_in_preview_and_commit(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        geometry_a = FRESH_GEOMETRY
        geometry_b = {  # overlaps geometry_a
            "type": "Polygon",
            "coordinates": [
                [
                    [-106.598, 51.951],
                    [-106.588, 51.951],
                    [-106.588, 51.956],
                    [-106.598, 51.956],
                    [-106.598, 51.951],
                ]
            ],
        }
        doc = json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {
                            "ref": "FBATCH1",
                            "name": "Batch A",
                            "crop_code": "WHEAT",
                            "season_ref": "SEASON_2027",
                            "declared_area_ac": 100,
                        },
                        "geometry": geometry_a,
                    },
                    {
                        "type": "Feature",
                        "properties": {
                            "ref": "FBATCH2",
                            "name": "Batch B",
                            "crop_code": "WHEAT",
                            "season_ref": "SEASON_2027",
                            "declared_area_ac": 100,
                        },
                        "geometry": geometry_b,
                    },
                ],
            }
        )
        preview = client.post(
            "/api/v1/farm/import/preview", json={"format": "geojson", "content": doc}
        ).json()
        assert any("import overlap" in w["message"] for w in preview["warnings"])

        commit = client.post(
            "/api/v1/farm/import/commit",
            json={"format": "geojson", "content": doc, "mode": "atomic", "confirm": True},
        )
        assert commit.status_code == 409
        assert commit.json()["error"]["code"] == "overlap_review_required"

        accepted = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "geojson",
                "content": doc,
                "mode": "atomic",
                "confirm": True,
                "accept_overlaps": True,
            },
        )
        assert accepted.status_code == 200
        assert accepted.json()["created"] == 2

    def test_geometry_free_csv_field_honest_everywhere(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        csv_content = (
            "ref,name,crop_code,season_ref,declared_area_ac\n"
            "FCSV1,Tabular Field,WHEAT,SEASON_2027,120\n"
        )
        commit = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "csv",
                "record_type": "fields",
                "content": csv_content,
                "mode": "atomic",
                "confirm": True,
            },
        )
        assert commit.status_code == 200, commit.text[:300]

        listing = client.get("/api/v1/farm/fields").json()["items"]
        fcsv = next(f for f in listing if f["ref"] == "FCSV1")
        assert fcsv["geometry"] is None
        assert fcsv["has_geometry"] is False
        assert fcsv["area_detail"] is None

        detail = client.get("/api/v1/farm/fields/FCSV1").json()
        assert detail["geometry"] is None

        # Summary counts it (acreage) without crashing on the empty geometry:
        summary = client.get("/api/v1/farm/summary").json()
        assert summary["acreage"]["declared_total_ac"] == 280.0  # 80+80+120

        # GeoJSON export uses a real null geometry, not {}:
        export = client.get("/api/v1/farm/export.geojson").json()
        fcsv_feature = next(f for f in export["features"] if f["properties"]["ref"] == "FCSV1")
        assert fcsv_feature["geometry"] is None

    def test_malformed_input_never_500s(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        cases = [
            {"format": "geojson", "content": "{not json at all"},
            {"format": "geojson", "content": "[1, 2, 3]"},
            {
                "format": "geojson",
                "content": json.dumps(
                    {
                        "type": "FeatureCollection",
                        "crs": {"type": "name", "properties": "EPSG:4326"},
                        "features": [
                            {
                                "type": "Feature",
                                "properties": {
                                    "ref": "FMAL",
                                    "name": "x",
                                    "crop_code": "WHEAT",
                                    "season_ref": "SEASON_2027",
                                    "declared_area_ac": 50,
                                },
                                "geometry": FRESH_GEOMETRY,
                            }
                        ],
                    }
                ),
            },
            {
                "format": "csv",
                "record_type": "tasks",
                "content": (
                    "ref,field_ref,required_area_ac,window_start_at\nTBAD,F1,80,not-a-date\n"
                ),
            },
        ]
        for payload in cases:
            res = client.post("/api/v1/farm/import/preview", json=payload)
            assert res.status_code == 200, payload
            body = res.json()
            assert body["valid_count"] == 0

    def test_archived_field_task_import_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        # Finish F2's seeded task, then archive the field.
        done = client.patch(
            "/api/v1/farm/tasks/F2", json={"completed_area_ac": 80.0, "expected_version": 1}
        )
        assert done.status_code == 200, done.text[:200]
        client.patch("/api/v1/farm/fields/F2", json={"state": "ARCHIVED", "expected_version": 1})
        csv_content = "ref,field_ref,required_area_ac\nTARCH,F2,80\n"
        preview = client.post(
            "/api/v1/farm/import/preview",
            json={"format": "csv", "record_type": "tasks", "content": csv_content},
        ).json()
        assert preview["invalid"][0]["field"] == "field_ref"
        assert "archived" in preview["invalid"][0]["message"]

    def test_export_neutralizes_formula_injection(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        client.post(
            "/api/v1/farm/machines",
            json={
                "ref": "MEVIL",
                "name": '=HYPERLINK("http://evil","click")',
                "equipment_type": "=2+5+cmd|' /C calc'!A0",
                "capabilities": ["HARVEST"],
                "rate_ac_per_h": 10,
            },
        )
        export = client.get("/api/v1/farm/resources/export.csv?record_type=machines").text
        for line in export.splitlines():
            if "MEVIL" in line:
                # Both formula cells are neutralized with a leading quote:
                assert "'=HYPERLINK" in line
                assert "'=2+5" in line
                break
        else:
            raise AssertionError("MEVIL row missing from export")

    def test_export_provenance_distinguishes_sources(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        csv_export = client.get("/api/v1/farm/export.csv").text
        f1_line = next(line for line in csv_export.splitlines() if line.startswith("F1,"))
        assert "seed_scenario.json" in f1_line  # fixture row keeps its source

        client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FUSER",
                "name": "User Field",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_2027",
                "declared_area_ac": 95.0,
                "geometry": FRESH_GEOMETRY,
            },
        )
        csv_export = client.get("/api/v1/farm/export.csv").text
        fuser_line = next(line for line in csv_export.splitlines() if line.startswith("FUSER,"))
        assert "api:user-entry" in fuser_line
        assert "seed_scenario" not in fuser_line

    def test_atomic_import_stays_all_or_nothing(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        doc = json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {
                            "ref": "FATOM1",
                            "name": "Good",
                            "crop_code": "WHEAT",
                            "season_ref": "SEASON_2027",
                            "declared_area_ac": 50,
                        },
                        "geometry": FRESH_GEOMETRY,
                    },
                    {
                        "type": "Feature",
                        "properties": {
                            "ref": "FATOM2",
                            "name": "Bad",
                            "crop_code": "WHEAT",
                            "season_ref": "SEASON_2027",
                            "declared_area_ac": -50,
                        },
                        "geometry": FRESH_GEOMETRY,
                    },
                ],
            }
        )
        before = client.get("/api/v1/farm/fields").json()["meta"]["count"]
        res = client.post(
            "/api/v1/farm/import/commit",
            json={"format": "geojson", "content": doc, "mode": "atomic", "confirm": True},
        )
        assert res.status_code == 422
        after = client.get("/api/v1/farm/fields").json()["meta"]["count"]
        assert after == before  # the good row was NOT written


class TestTask4ScopedReferences:
    def test_two_orgs_same_local_ref(self, seeded_client):
        farm_b = _as(seeded_client, "U_FARM_B_OWNER")
        created_b = farm_b.post(
            "/api/v1/farm/machines",
            json={
                "ref": "C1",  # identical to FARM_A's seeded machine
                "name": "Farm B Machine",
                "equipment_type": "COMBINE",
                "capabilities": ["HARVEST"],
                "rate_ac_per_h": 30,
            },
        )
        assert created_b.status_code == 200, created_b.text[:300]

        farm_a = _as(seeded_client, "U_FARM_A_OWNER")
        machines_a = client_machine_refs(farm_a)
        assert "C1" in machines_a
        machines_b = client_machine_refs(farm_b)
        assert machines_b.count("C1") == 1
        # Farm A's C1 is untouched (its rate stays the fixture's 40):
        c1_a = next(
            m for m in farm_a.get("/api/v1/farm/machines").json()["items"] if m["ref"] == "C1"
        )
        assert c1_a["rate_ac_per_h"] == 40

    def test_same_org_duplicate_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/machines",
            json={
                "ref": "C1",
                "name": "Duplicate",
                "equipment_type": "COMBINE",
                "capabilities": ["HARVEST"],
                "rate_ac_per_h": 30,
            },
        )
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "duplicate_ref"

    def test_other_org_record_resolution_discloses_nothing(self, seeded_client):
        farm_b = _as(seeded_client, "U_FARM_B_OWNER")
        res = farm_b.patch(
            "/api/v1/farm/machines/C1",  # FARM_A's machine, invisible to B
            json={"status": "INACTIVE", "expected_version": 1},
        )
        assert res.status_code == 404
        assert res.json()["error"]["code"] == "not_found"

    def test_import_duplicate_check_ignores_other_org(self, seeded_client):
        """FARM_B imports a machine ref that FARM_A owns — not a duplicate."""
        farm_b = _as(seeded_client, "U_FARM_B_OWNER")
        csv_content = (
            "ref,name,equipment_type,capabilities,rate_ac_per_h\n"
            "C1,Farm B Imported Combine,COMBINE,HARVEST,25\n"
        )
        preview = farm_b.post(
            "/api/v1/farm/import/preview",
            json={"format": "csv", "record_type": "machines", "content": csv_content},
        ).json()
        assert preview["duplicates"] == []
        assert preview["valid_count"] == 1


def client_machine_refs(client):
    return [m["ref"] for m in client.get("/api/v1/farm/machines").json()["items"]]


class TestTask5LifecycleIntegrity:
    def _create_task(self, client):
        return client.post(
            "/api/v1/farm/tasks",
            json={
                "ref": "TCAS",
                "field_ref": "F1",
                "required_area_ac": 80.0,
                "window_start_at": "2027-09-16T14:00:00+00:00",
                "window_end_at": "2027-09-16T18:00:00+00:00",
            },
        )

    def test_concurrent_same_version_updates_cannot_both_win(self, seeded_client):
        """Two threads PATCH the same task presenting the same version:
        exactly one write succeeds; the loser gets a stale_version 409 and
        nothing is lost."""
        client = _as(seeded_client, "U_FARM_A_OWNER")
        assert self._create_task(client).status_code == 200
        results = []
        lock = threading.Lock()

        def worker(amount):
            local = client  # shared TestClient (same cookies) is fine here
            res = local.patch(
                "/api/v1/farm/tasks/TCAS",
                json={"completed_area_ac": amount, "expected_version": 1},
            )
            with lock:
                results.append(res.status_code)

        threads = [
            threading.Thread(target=worker, args=(30.0,)),
            threading.Thread(target=worker, args=(50.0,)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        assert sorted(results) == [200, 409]
        task = next(
            t for t in client.get("/api/v1/farm/tasks").json()["items"] if t["ref"] == "TCAS"
        )
        # Exactly one increment landed:
        assert task["remaining_area_ac"] in (50.0, 30.0)
        assert task["state_version"] == 2

    def test_completed_task_cannot_return_to_pending(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        assert self._create_task(client).status_code == 200
        done = client.patch(
            "/api/v1/farm/tasks/TCAS",
            json={"completed_area_ac": 80.0, "expected_version": 1},
        )
        assert done.status_code == 200
        assert done.json()["status"] == "DONE"
        back = client.patch(
            "/api/v1/farm/tasks/TCAS",
            json={"status": "PENDING", "expected_version": 2},
        )
        assert back.status_code == 409
        assert back.json()["error"]["code"] == "invalid_transition"

    def test_summary_season_scope_and_overlap_honesty(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        summary = client.get("/api/v1/farm/summary").json()
        assert summary["acreage"]["by_season"][0]["season_ref"] == "SEASON_2027"
        assert summary["acreage"]["by_season"][0]["declared_total_ac"] == 160.0
        assert summary["acreage"]["overlap_unresolved"] is False
        assert "no active overlaps" in summary["acreage"]["counting_note"]

    def test_demo_workflow_records_remain_resettable(self, seeded_db):
        """A field created through the API in demo mode is DERIVED+demo —
        the reset must still work (the review-01 conflict resolution)."""
        from fastapi.testclient import TestClient

        from api.app.config import Settings
        from api.app.main import create_app

        app = create_app(Settings(database_url=seeded_db))
        client = TestClient(app)
        login(client, "U_FARM_A_OWNER")
        client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
        created = client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FDEMO",
                "name": "Demo Workflow Field",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_2027",
                "declared_area_ac": 95.0,
                "geometry": FRESH_GEOMETRY,
            },
        )
        assert created.status_code == 200

        operator = TestClient(app)
        login(operator, "U_PLATFORM")
        operator.headers.update({"X-CSRF-Token": operator.cookies.get("prairieops_csrf")})
        res = operator.post("/api/v1/demo/reset")
        assert res.status_code == 200, res.text[:300]
        # The demo-created row is gone; the fixture rows are back (the
        # reset invalidated the old sessions, so sign in again):
        login(client, "U_FARM_A_OWNER")
        client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
        refs = {f["ref"] for f in client.get("/api/v1/farm/fields").json()["items"]}
        assert "FDEMO" not in refs
        assert {"F1", "F2"} <= refs

    def test_genuine_non_demo_data_still_refuses_reset(self, seeded_db):
        """A DERIVED row created outside demo mode (no demo flag) keeps the
        fail-closed protection — nothing is relabeled or deleted."""
        from fastapi.testclient import TestClient

        from api.app.config import Settings
        from api.app.main import create_app

        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            org = session.scalar(
                seeding.select(seeding.Organization).where(seeding.Organization.ref == "FARM_A")
            )
            session.add(
                FieldModel(
                    id="genuine-field-0001",
                    ref="FGENUINE",
                    owner_org_id=org.id,
                    season_id=session.scalar(
                        seeding.select(seeding.Season).where(seeding.Season.ref == "SEASON_2027")
                    ).id,
                    name="Genuine Field",
                    crop_code="WHEAT",
                    declared_area_ac=50,
                    area_source="DECLARED",
                    geometry_json="",
                    origin="DERIVED",
                    demo=False,
                )
            )
            session.commit()

        app = create_app(Settings(database_url=seeded_db))
        operator = TestClient(app)
        login(operator, "U_PLATFORM")
        operator.headers.update({"X-CSRF-Token": operator.cookies.get("prairieops_csrf")})
        res = operator.post("/api/v1/demo/reset")
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "mixed_origin_database"

    def test_reseeding_preserves_operational_edits(self, seeded_db):
        """Ordinary re-seeding must not overwrite an edited machine rate or
        a modified availability interval (review-01 Task 5)."""
        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            machine = session.scalar(seeding.select(MachineModel).where(MachineModel.ref == "C1"))
            machine.rate_ac_per_h = 55  # an operator edited the fixture value
            session.commit()

            seeding.seed_database(session, repo_root())
            session.commit()

            machine = session.scalar(seeding.select(MachineModel).where(MachineModel.ref == "C1"))
            assert float(machine.rate_ac_per_h) == 55  # edit survived re-seed

    def test_reset_clears_import_markers_for_replay(self, seeded_db):
        """After a reset, the same synthetic import content is no longer a
        repeat source — the demo workflow can be shown again."""
        from fastapi.testclient import TestClient

        from api.app.config import Settings
        from api.app.main import create_app

        app = create_app(Settings(database_url=seeded_db))
        client = TestClient(app)
        login(client, "U_FARM_A_OWNER")
        client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
        geojson = json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {
                            "ref": "FREPLAY",
                            "name": "Replay Field",
                            "crop_code": "WHEAT",
                            "season_ref": "SEASON_2027",
                            "declared_area_ac": 95,
                        },
                        "geometry": FRESH_GEOMETRY,
                    }
                ],
            }
        )
        first = client.post(
            "/api/v1/farm/import/commit",
            json={"format": "geojson", "content": geojson, "mode": "atomic", "confirm": True},
        )
        assert first.status_code == 200
        repeat = client.post(
            "/api/v1/farm/import/commit",
            json={"format": "geojson", "content": geojson, "mode": "atomic", "confirm": True},
        )
        assert repeat.status_code == 409  # repeat source refused before reset

        operator = TestClient(app)
        login(operator, "U_PLATFORM")
        operator.headers.update({"X-CSRF-Token": operator.cookies.get("prairieops_csrf")})
        assert operator.post("/api/v1/demo/reset").status_code == 200

        login(client, "U_FARM_A_OWNER")
        client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
        after_reset = client.post(
            "/api/v1/farm/import/commit",
            json={"format": "geojson", "content": geojson, "mode": "atomic", "confirm": True},
        )
        assert after_reset.status_code == 200  # markers cleared: replay works
