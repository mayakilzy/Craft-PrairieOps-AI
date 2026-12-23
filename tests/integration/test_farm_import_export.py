"""P02-T02..T06 integration: CSV/GeoJSON import preview/commit and exports.

Preview writes zero rows; atomic commit either lands the whole valid batch
or nothing; duplicate identifiers and repeat sources are recognized;
invalid input is rejected with field-specific errors and the database
state stays intact; cross-tenant identifiers leak nothing.
"""

import json

from conftest import login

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


def _feature(ref="FX9", declared=95.0, geometry=None, **props):
    return {
        "type": "Feature",
        "properties": {
            "ref": ref,
            "name": f"Imported {ref}",
            "crop_code": "WHEAT",
            "season_ref": "SEASON_2027",
            "declared_area_ac": declared,
            **props,
        },
        "geometry": geometry or FRESH_GEOMETRY,
    }


def _geojson(features):
    return json.dumps({"type": "FeatureCollection", "features": features})


def _field_count(client):
    return client.get("/api/v1/farm/fields").json()["meta"]["count"]


class TestPreviewWritesZero:
    def test_preview_reports_without_writes(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        before = _field_count(client)
        res = client.post(
            "/api/v1/farm/import/preview",
            json={"format": "geojson", "content": _geojson([_feature()])},
        )
        assert res.status_code == 200, res.text[:400]
        body = res.json()
        assert body["writes"] == 0
        assert body["valid_count"] == 1
        assert body["invalid"] == []
        assert len(body["source_hash"]) == 64
        assert _field_count(client) == before  # preview changed nothing

    def test_preview_flags_invalid_rows_without_writes(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        before = _field_count(client)
        res = client.post(
            "/api/v1/farm/import/preview",
            json={
                "format": "geojson",
                "content": _geojson([_feature(ref="FBAD"), _feature(ref="FGOOD")]),
                # One invalid feature: negative acreage
            },
        )
        # Both are structurally valid here; make one invalid explicitly:
        invalid_feature = _feature(ref="FBAD", declared=-10.0)
        res = client.post(
            "/api/v1/farm/import/preview",
            json={"format": "geojson", "content": _geojson([invalid_feature, _feature()])},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["writes"] == 0
        assert body["valid_count"] == 1
        assert body["invalid"][0]["field"] == "declared_area_ac"
        assert _field_count(client) == before


class TestCommitAndRepeat:
    def test_atomic_commit_lands_once_then_repeat_recognized(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        before = _field_count(client)
        commit = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "geojson",
                "content": _geojson([_feature()]),
                "mode": "atomic",
                "confirm": True,
            },
        )
        assert commit.status_code == 200, commit.text[:400]
        assert commit.json()["created"] == 1
        assert _field_count(client) == before + 1

        # Exact same content again: recognized, refused, nothing double-written.
        repeat = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "geojson",
                "content": _geojson([_feature()]),
                "mode": "atomic",
                "confirm": True,
            },
        )
        assert repeat.status_code == 409
        assert repeat.json()["error"]["code"] == "repeat_source"
        assert _field_count(client) == before + 1

    def test_atomic_commit_refuses_invalid_and_writes_nothing(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        before = _field_count(client)
        bad = _feature(ref="FBAD", declared=-10.0)
        res = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "geojson",
                "content": _geojson([bad, _feature(ref="FGOOD")]),
                "mode": "atomic",
                "confirm": True,
            },
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "import_invalid"
        assert _field_count(client) == before  # the good row was NOT written

    def test_duplicate_identifier_recognized(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        before = _field_count(client)
        preview = client.post(
            "/api/v1/farm/import/preview",
            json={"format": "geojson", "content": _geojson([_feature(ref="F1")])},
        )
        assert preview.status_code == 200
        assert preview.json()["duplicates"] == [
            {"row": None, "ref": "F1", "reason": "duplicate_ref_exists"}
        ]

        commit = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "geojson",
                "content": _geojson([_feature(ref="F1")]),
                "mode": "atomic",
                "confirm": True,
            },
        )
        assert commit.status_code == 422
        assert commit.json()["error"]["code"] == "import_invalid"
        assert _field_count(client) == before

    def test_commit_requires_confirmation(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/import/commit",
            json={"format": "geojson", "content": _geojson([_feature()]), "mode": "atomic"},
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "confirmation_required"

    def test_per_row_mode_reports_each_row(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        other_geometry = {
            "type": "Polygon",
            "coordinates": [
                [
                    [-106.65, 51.94],
                    [-106.64, 51.94],
                    [-106.64, 51.945],
                    [-106.65, 51.945],
                    [-106.65, 51.94],
                ]
            ],
        }
        res = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "geojson",
                "content": _geojson(
                    [_feature(ref="F1"), _feature(ref="FPER", geometry=other_geometry)]
                ),
                "mode": "per_row",
                "confirm": True,
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["created"] == 1
        results = {row["ref"]: row["result"] for row in body["rows"]}
        assert results["F1"] == "skipped_duplicate"
        assert results["FPER"] == "created"


class TestCsvImport:
    def test_machine_csv_import_round_trip(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        csv_content = (
            "ref,name,equipment_type,capabilities,rate_ac_per_h\n"
            "MCSV1,Imported Combine,COMBINE,HARVEST;MOW,30.5\n"
            "MCSV2,Imported Truck,TRUCK,HAUL,0.5\n"
        )
        preview = client.post(
            "/api/v1/farm/import/preview",
            json={"format": "csv", "record_type": "machines", "content": csv_content},
        )
        assert preview.status_code == 200, preview.text[:400]
        assert preview.json()["valid_count"] == 2
        assert preview.json()["writes"] == 0

        commit = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "csv",
                "record_type": "machines",
                "content": csv_content,
                "mode": "atomic",
                "confirm": True,
            },
        )
        assert commit.status_code == 200
        assert commit.json()["created"] == 2

        machines = {m["ref"]: m for m in client.get("/api/v1/farm/machines").json()["items"]}
        assert machines["MCSV1"]["capabilities"] == ["HARVEST", "MOW"]
        assert machines["MCSV1"]["rate_ac_per_h"] == 30.5

    def test_csv_missing_header_rejected_with_schema(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/import/preview",
            json={
                "format": "csv",
                "record_type": "machines",
                "content": "ref,name\nM1,Missing columns",
            },
        )
        assert res.status_code == 422
        details = res.json()["error"]["details"]["missing"]
        assert "equipment_type" in details

    def test_csv_negative_rate_row_error(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        csv_content = (
            "ref,name,equipment_type,capabilities,rate_ac_per_h\n"
            "MBAD,Negative Rate,COMBINE,HARVEST,-5\n"
        )
        res = client.post(
            "/api/v1/farm/import/preview",
            json={"format": "csv", "record_type": "machines", "content": csv_content},
        )
        assert res.status_code == 200
        assert res.json()["invalid"][0]["field"] == "rate_ac_per_h"

    def test_task_csv_with_cross_tenant_field_rejected(self, seeded_client):
        """P02-T06: FARM_B cannot reference FARM_A's field in an import."""
        client = _as(seeded_client, "U_FARM_B_OWNER")
        csv_content = "ref,field_ref,required_area_ac\nTSTEAL,F1,80\n"
        res = client.post(
            "/api/v1/farm/import/preview",
            json={"format": "csv", "record_type": "tasks", "content": csv_content},
        )
        assert res.status_code == 200
        assert res.json()["invalid"][0]["field"] == "field_ref"
        # And nothing was written:
        assert client.get("/api/v1/farm/tasks").json()["meta"]["count"] == 0

    def test_task_csv_end_before_start_row_error(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        csv_content = (
            "ref,field_ref,required_area_ac,window_start_at,window_end_at\n"
            "TWIN,F2,80,2027-09-16T18:00:00+00:00,2027-09-16T14:00:00+00:00\n"
        )
        res = client.post(
            "/api/v1/farm/import/preview",
            json={"format": "csv", "record_type": "tasks", "content": csv_content},
        )
        assert res.status_code == 200
        assert res.json()["invalid"][0]["field"] == "window_end_at"


class TestGeometryRejections:
    """P02-T03: field-specific rejections, state intact after each."""

    def _preview(self, client, geometry, crs=None):
        return client.post(
            "/api/v1/farm/import/preview",
            json={
                "format": "geojson",
                "content": _geojson([_feature(ref="FGEOM", geometry=geometry)]),
                "crs": crs,
            },
        )

    def test_self_intersecting_polygon_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        bowtie = {
            "type": "Polygon",
            "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]],
        }
        res = self._preview(client, bowtie)
        assert res.status_code == 200
        assert res.json()["valid_count"] == 0
        assert "self-intersecting" in res.json()["invalid"][0]["message"]
        # The direct API path rejects it too (see invalid_geometry below),
        # and nothing was written by the preview:
        assert _field_count(client) == 2

    def test_invalid_crs_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = self._preview(client, FRESH_GEOMETRY, crs="EPSG:26913")
        assert res.status_code == 200
        assert res.json()["valid_count"] == 0
        assert res.json()["invalid"][0]["field"] == "crs"

    def test_api_create_with_invalid_polygon_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        unclosed = {
            "type": "Polygon",
            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]],
        }
        res = client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FBADGEO",
                "name": "Bad Geometry",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_2027",
                "declared_area_ac": 50.0,
                "geometry": unclosed,
            },
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "invalid_geometry"
        assert "not closed" in res.json()["error"]["details"]["geometry"][0]
        # State intact:
        assert _field_count(client) == 2

    def test_negative_acreage_rejected(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FNEG",
                "name": "Negative",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_2027",
                "declared_area_ac": -5.0,
                "geometry": FRESH_GEOMETRY,
            },
        )
        assert res.status_code == 422  # pydantic gt=0
        assert _field_count(client) == 2


class TestAreaDiscrepancy:
    """P02-T04: declared vs computed beyond tolerance warns, both shown."""

    def test_discrepancy_warning_with_both_values(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        # Geometry ~95 acres, declared 50 → ~90% difference.
        res = client.post("/api/v1/farm/fields", json=_feature_props(ref="FDIFF", declared=50.0))
        assert res.status_code == 200, res.text[:400]
        detail = res.json()["area_detail"]
        assert detail["status"] == "REVIEW_REQUIRED"
        assert detail["declared_area_ac"] == 50.0
        assert 90.0 < detail["computed_area_ac"] < 100.0
        assert detail["difference_pct"] > detail["tolerance_pct"]
        # Acres, not degrees squared (0.01°×0.005° = 5e-5 deg²):
        assert detail["computed_area_ac"] != 0.01 * 0.005

    def test_import_preview_warns_on_discrepancy(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        res = client.post(
            "/api/v1/farm/import/preview",
            json={
                "format": "geojson",
                "content": _geojson([_feature(ref="FDIFF", declared=50.0)]),
            },
        )
        assert res.status_code == 200
        warning = res.json()["warnings"][0]
        assert "review required" in warning["message"]
        assert warning["ref"] == "FDIFF"


def _feature_props(ref, declared):
    return {
        "ref": ref,
        "name": f"Discrepancy {ref}",
        "crop_code": "WHEAT",
        "season_ref": "SEASON_2027",
        "declared_area_ac": declared,
        "geometry": FRESH_GEOMETRY,
    }


class TestOverlap:
    """P02-T05: same-season overlap gated by review; different season free;
    acreage totals never double-count."""

    def test_same_season_overlap_requires_acknowledgement(self, seeded_client):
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
        body = {
            "ref": "FOVER",
            "name": "Overlapping Field",
            "crop_code": "WHEAT",
            "season_ref": "SEASON_2027",
            "declared_area_ac": 200.0,
            "geometry": overlapping,
        }
        res = client.post("/api/v1/farm/fields", json=body)
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "overlap_review_required"
        assert res.json()["error"]["details"]["overlaps"] == ["F1"]

        accepted = client.post("/api/v1/farm/fields", json={**body, "accept_overlap": True})
        assert accepted.status_code == 200, accepted.text[:300]
        assert accepted.json()["overlap_with"] == ["F1"]

    def test_different_season_overlap_is_free(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        client.post(
            "/api/v1/farm/seasons",
            json={"ref": "SEASON_2026", "year": 2026},
        )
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
        res = client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FPREV",
                "name": "Previous Season Field",
                "crop_code": "CANOLA",
                "season_ref": "SEASON_2026",
                "declared_area_ac": 200.0,
                "geometry": overlapping,
            },
        )
        assert res.status_code == 200, res.text[:300]
        assert res.json()["overlap_with"] == []  # different season: no warning

    def test_summary_counts_each_field_once(self, seeded_client):
        client = _as(seeded_client, "U_FARM_A_OWNER")
        # Accept one overlapping field, then verify totals are simple sums
        # (each field counted once) and the overlap pair is surfaced.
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
                "ref": "FOVER",
                "name": "Overlapping Field",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_2027",
                "declared_area_ac": 200.0,
                "geometry": overlapping,
                "accept_overlap": True,
            },
        )
        summary = client.get("/api/v1/farm/summary").json()
        assert summary["acreage"]["declared_total_ac"] == 360.0  # 80+80+200
        pairs = [p["fields"] for p in summary["fields"]["overlap_pairs"]]
        assert ["F1", "FOVER"] in pairs


class TestCrossTenantExports:
    """P02-T06: exports stay scoped; farm B never receives farm A data."""

    def test_csv_export_scoped_to_own_org(self, seeded_client):
        client = _as(seeded_client, "U_FARM_B_OWNER")
        res = client.get("/api/v1/farm/export.csv")
        assert res.status_code == 200
        refs = {line.split(",")[0] for line in res.text.strip().splitlines()[1:]}
        assert refs == {"FB1"}

    def test_geojson_export_scoped_to_own_org(self, seeded_client):
        client = _as(seeded_client, "U_FARM_B_OWNER")
        res = client.get("/api/v1/farm/export.geojson")
        assert res.status_code == 200
        payload = res.json()
        assert payload["meta"]["org_ref"] == "FARM_B"
        assert [f["properties"]["ref"] for f in payload["features"]] == ["FB1"]
        assert "F1" not in res.text and "F2" not in res.text

    def test_resources_export_scoped_and_audited(self, seeded_client):
        farm_b = _as(seeded_client, "U_FARM_B_OWNER")
        res = farm_b.get("/api/v1/farm/resources/export.csv?record_type=machines")
        assert res.status_code == 200
        assert (
            res.text.strip()
            .splitlines()[0]
            .startswith("ref,name,equipment_type,capabilities,rate_ac_per_h,rate_unit,status")
        )
        assert len(res.text.strip().splitlines()) == 1  # header only: B has no machines
        assert "C1" not in res.text  # FARM_A's machine never leaks

        audit = farm_b.get("/api/v1/governance/audit").json()["items"]
        assert any(e["action"] == "farm.exported" for e in audit)

    def test_cross_tenant_field_detail_is_generic_404(self, seeded_client):
        client = _as(seeded_client, "U_FARM_B_OWNER")
        res = client.get("/api/v1/farm/fields/F1")
        assert res.status_code == 404
        assert res.json()["error"]["code"] == "not_found"
