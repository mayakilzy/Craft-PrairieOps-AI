"""Pre-merge maintenance regression tests (P02 approval, Step 1).

Acreage persistence minimum on create/update/import, legacy zero-area
safety, and the disposable_demo demo-mode guard.
"""

import json

from conftest import login
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.app.config import Settings
from api.app.db import create_session_factory
from api.app.main import create_app
from api.app.modules.farm.models import Field
from api.app.modules.governance.models import AppUser, Membership, Organization

GEOMETRY = {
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


def _owner_client(seeded_db, **settings_overrides):
    client = TestClient(create_app(Settings(database_url=seeded_db, **settings_overrides)))
    if settings_overrides.get("demo_mode") is False:
        # Outside demo mode the SYNTHETIC personas cannot sign in (P01-T06);
        # a real PUBLIC-origin user exercises the same code path.
        _seed_real_user(seeded_db)
        login(client, "U_REAL", password="real-pass-1")
    else:
        login(client, "U_FARM_A_OWNER")
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    return client


def _seed_real_user(seeded_db):
    from api.app.security import hash_password

    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        org_id = session.scalar(select(Organization.id).where(Organization.ref == "FARM_A"))
        session.add(
            AppUser(
                id="real-user-0000000000000001",
                ref="U_REAL",
                display_name="Real (non-demo) User",
                password_hash=hash_password("real-pass-1"),
                origin="PUBLIC",
                is_active=True,
            )
        )
        session.add(
            Membership(
                id="real-membership-00000001",
                user_id="real-user-0000000000000001",
                org_id=org_id,
                role="FARM_OWNER",
                is_active=True,
            )
        )
        session.commit()


class TestDeclaredAcreageMinimum:
    def test_create_below_minimum_is_rejected(self, seeded_db):
        client = _owner_client(seeded_db)
        res = client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FTINYDECL",
                "name": "Too Small",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_2027",
                "declared_area_ac": 0.001,
                "geometry": GEOMETRY,
            },
        )
        assert res.status_code == 422
        assert "0.01" in res.text  # the persistence minimum is named

    def test_update_below_minimum_is_rejected(self, seeded_db):
        client = _owner_client(seeded_db)
        res = client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FOKDECL",
                "name": "Valid Field",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_2027",
                "declared_area_ac": 95.0,
                "geometry": GEOMETRY,
            },
        )
        assert res.status_code == 200
        field_id = res.json()["id"]
        patch = client.patch(
            f"/api/v1/farm/fields/{field_id}",
            json={"declared_area_ac": 0.005},
        )
        assert patch.status_code == 422
        assert "0.01" in patch.text

    def test_import_below_minimum_is_rejected_per_row(self, seeded_db):
        client = _owner_client(seeded_db)
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "ref": "FTINYIMPORT",
                        "name": "Tiny Import",
                        "crop_code": "WHEAT",
                        "season_ref": "SEASON_2027",
                        "declared_area_ac": 0.005,
                    },
                    "geometry": GEOMETRY,
                }
            ],
        }
        res = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "geojson",
                "content": json.dumps(geojson),
                "mode": "atomic",
                "confirm": True,
            },
        )
        # Atomic mode refuses invalid rows with the per-row reason.
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "import_invalid"
        assert "0.01" in res.text

    def test_legacy_zero_area_record_reads_without_error(self, seeded_db):
        """A legacy row with zero declared acreage (impossible through the
        API since the minimum) must not turn a field read into an
        unhandled exception."""
        field_id = "legacy-zero-field-000000000001"
        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            from sqlalchemy import select

            from api.app.modules.farm.models import Season
            from api.app.modules.governance.models import Organization

            org_id = session.scalar(select(Organization.id).where(Organization.ref == "FARM_A"))
            season_id = session.scalar(select(Season.id).where(Season.ref == "SEASON_2027"))
            session.add(
                Field(
                    id=field_id,
                    ref="FLEGACYZERO",
                    owner_org_id=org_id,
                    season_id=season_id,
                    name="Legacy Zero",
                    crop_code="WHEAT",
                    geometry_json=json.dumps(GEOMETRY),
                    declared_area_ac=0.0,
                    computed_area_ac=10.0,
                    area_comparison="REVIEW_REQUIRED",
                )
            )
            session.commit()

        client = _owner_client(seeded_db)
        res = client.get("/api/v1/farm/fields/FLEGACYZERO")
        assert res.status_code == 200, res.text[:300]
        detail = res.json()
        assert detail["area_detail"]["status"] == "REVIEW_REQUIRED"


class TestDisposableDemoGuard:
    def test_disposable_demo_requires_demo_mode(self, seeded_db):
        """Outside an explicitly enabled demo environment the
        disposable_demo acknowledgment cannot mark imports disposable —
        the request is refused (fail closed)."""
        client = _owner_client(seeded_db, demo_mode=False)
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "ref": "FGUARD",
                        "name": "Guarded Import",
                        "crop_code": "WHEAT",
                        "season_ref": "SEASON_2027",
                        "declared_area_ac": 95.0,
                    },
                    "geometry": GEOMETRY,
                }
            ],
        }
        res = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "geojson",
                "content": json.dumps(geojson),
                "mode": "atomic",
                "confirm": True,
                "disposable_demo": True,
            },
        )
        assert res.status_code == 400
        assert res.json()["error"]["code"] == "demo_mode_required"

    def test_plain_import_still_works_outside_demo_mode(self, seeded_db):
        """The guard only rejects the acknowledgment flag — ordinary
        imports are unaffected when demo mode is off."""
        client = _owner_client(seeded_db, demo_mode=False)
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "ref": "FPLAIN",
                        "name": "Plain Import",
                        "crop_code": "WHEAT",
                        "season_ref": "SEASON_2027",
                        "declared_area_ac": 95.0,
                    },
                    "geometry": GEOMETRY,
                }
            ],
        }
        res = client.post(
            "/api/v1/farm/import/commit",
            json={
                "format": "geojson",
                "content": json.dumps(geojson),
                "mode": "atomic",
                "confirm": True,
            },
        )
        assert res.status_code == 200, res.text[:300]
        body = res.json()
        rows = body.get("results") or body.get("rows") or []
        assert rows and rows[0]["result"] == "created"
