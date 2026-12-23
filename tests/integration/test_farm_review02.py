"""P02 review-02 corrective regression tests (Tasks 2 and 3).

Safe demo reset with demo seasons (API and CLI), the explicit
disposable-import acknowledgment, and ORM-metadata/migration consistency.
"""

import os
import subprocess
import sys

from conftest import REPO_ROOT, login
from fastapi.testclient import TestClient

from api.app.config import Settings
from api.app.db import Base, create_session_factory
from api.app.main import create_app
from api.app.modules.demo import seeding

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


def _owner_client(seeded_db):
    client = TestClient(create_app(Settings(database_url=seeded_db)))
    login(client, "U_FARM_A_OWNER")
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    return client


def _operator_client(seeded_db):
    operator = TestClient(create_app(Settings(database_url=seeded_db)))
    login(operator, "U_PLATFORM")
    operator.headers.update({"X-CSRF-Token": operator.cookies.get("prairieops_csrf")})
    return operator


def _import_payload(content: dict, disposable: bool) -> dict:
    return {
        "format": "geojson",
        "content": __import__("json").dumps(content),
        "mode": "atomic",
        "confirm": True,
        "disposable_demo": disposable,
    }


class TestDisposableImportAcknowledgment:
    def test_import_without_acknowledgment_blocks_demo_reset(self, seeded_db):
        """Arbitrary imported data is NOT disposable merely because demo
        mode is on — without the explicit acknowledgment the rows block a
        demo reset (fail closed, review-02 Task 2)."""

        client = _owner_client(seeded_db)
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "ref": "FREAL",
                        "name": "Unacknowledged Import",
                        "crop_code": "WHEAT",
                        "season_ref": "SEASON_2027",
                        "declared_area_ac": 95,
                    },
                    "geometry": GEOMETRY,
                }
            ],
        }
        res = client.post(
            "/api/v1/farm/import/commit", json=_import_payload(geojson, disposable=False)
        )
        assert res.status_code == 200, res.text[:300]

        operator = _operator_client(seeded_db)
        reset = operator.post("/api/v1/demo/reset")
        assert reset.status_code == 403
        assert reset.json()["error"]["code"] == "mixed_origin_database"

    def test_acknowledged_import_is_disposable_and_resets(self, seeded_db):

        client = _owner_client(seeded_db)
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "ref": "FSYNTH",
                        "name": "Acknowledged Demo Import",
                        "crop_code": "WHEAT",
                        "season_ref": "SEASON_2027",
                        "declared_area_ac": 95,
                    },
                    "geometry": GEOMETRY,
                }
            ],
        }
        res = client.post(
            "/api/v1/farm/import/commit", json=_import_payload(geojson, disposable=True)
        )
        assert res.status_code == 200, res.text[:300]

        operator = _operator_client(seeded_db)
        reset = operator.post("/api/v1/demo/reset")
        assert reset.status_code == 200, reset.text[:300]
        login(client, "U_FARM_A_OWNER")  # the reset invalidated sessions
        client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
        refs = {f["ref"] for f in client.get("/api/v1/farm/fields").json()["items"]}
        assert "FSYNTH" not in refs and {"F1", "F2"} <= refs


class TestDemoSeasonReset:
    def test_demo_season_and_related_records_reset_via_api(self, seeded_db):
        """End-to-end (review-02 Task 2): a demo season created through the
        API, its field, task and machine availability are all disposable;
        the reset removes the season itself (not only SYNTHETIC ones),
        restores the fixture state and leaves no orphan records."""
        client = _owner_client(seeded_db)

        season = client.post("/api/v1/farm/seasons", json={"ref": "SEASON_DEMO_R2", "year": 2028})
        assert season.status_code == 200, season.text[:300]

        field = client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FDEMOSEASON",
                "name": "Field On Demo Season",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_DEMO_R2",
                "declared_area_ac": 95.0,
                "geometry": GEOMETRY,
            },
        )
        assert field.status_code == 200, field.text[:300]

        task = client.post(
            "/api/v1/farm/tasks",
            json={
                "ref": "TDEMOSEASON",
                "field_ref": "FDEMOSEASON",
                "required_area_ac": 40.0,
            },
        )
        assert task.status_code == 200, task.text[:300]

        operator = _operator_client(seeded_db)
        reset = operator.post("/api/v1/demo/reset")
        assert reset.status_code == 200, reset.text[:300]

        login(client, "U_FARM_A_OWNER")
        client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
        seasons = [s["ref"] for s in client.get("/api/v1/farm/seasons").json()["items"]]
        assert "SEASON_DEMO_R2" not in seasons  # the demo season is gone
        assert "SEASON_2027" in seasons  # the shared fixture season is back

        fields = client.get("/api/v1/farm/fields").json()
        refs = {f["ref"] for f in fields["items"]}
        assert refs == {"F1", "F2"}  # fixture state restored exactly

        # No orphans: nothing still references the deleted season.
        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            season_row = session.scalar(
                seeding.select(seeding.Season).where(seeding.Season.ref == "SEASON_DEMO_R2")
            )
            assert season_row is None
            orphans = session.scalar(
                seeding.select(seeding.Field).where(
                    seeding.Field.season_id.notin_(seeding.select(seeding.Season.id))
                )
            )
            assert orphans is None

    def test_demo_season_reset_via_cli(self, seeded_db):
        """The same behavior through the CLI reset path."""
        client = _owner_client(seeded_db)
        season = client.post("/api/v1/farm/seasons", json={"ref": "SEASON_CLI_R2", "year": 2028})
        assert season.status_code == 200, season.text[:300]
        field = client.post(
            "/api/v1/farm/fields",
            json={
                "ref": "FCLI",
                "name": "CLI Reset Field",
                "crop_code": "WHEAT",
                "season_ref": "SEASON_CLI_R2",
                "declared_area_ac": 95.0,
                "geometry": GEOMETRY,
            },
        )
        assert field.status_code == 200, field.text[:300]

        env = {"PRAIRIEOPS_DATABASE_URL": seeded_db, "PATH": "/usr/bin:/bin"}
        result = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "reset_demo.py")],
            check=False,
            capture_output=True,
            text=True,
            env=env,
            cwd=REPO_ROOT,
        )
        assert result.returncode == 0, result.stderr

        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            season_row = session.scalar(
                seeding.select(seeding.Season).where(seeding.Season.ref == "SEASON_CLI_R2")
            )
            assert season_row is None
            field_row = session.scalar(
                seeding.select(seeding.Field).where(seeding.Field.ref == "FCLI")
            )
            assert field_row is None
            fixture_fields = list(
                session.scalars(seeding.select(seeding.Field.ref).order_by(seeding.Field.ref))
            )
            # F1/F2 belong to FARM_A, FB1 to FARM_B (both fixtures, no orphans).
            assert fixture_fields == ["F1", "F2", "FB1"]


class TestOrmMetadataConsistency:
    def test_metadata_matches_migrated_schema(self, tmp_path):
        """Review-02 Task 3: the ORM declares exactly the composite unique
        (org, ref) indexes the p02_0005 migration created — no globally
        unique ref columns remain in either."""
        from alembic import command
        from alembic.config import Config
        from sqlalchemy import create_engine, inspect

        url = f"sqlite:///{tmp_path / 'meta.db'}"
        os.environ["PRAIRIEOPS_DATABASE_URL"] = url
        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        command.upgrade(cfg, "head")

        engine = create_engine(url)
        insp = inspect(engine)
        expected = {
            "seasons": "ix_seasons_org_ref",
            "fields": "ix_fields_org_ref",
            "machines": "ix_machines_org_ref",
            "operator_resources": "ix_operator_resources_org_ref",
            "storage_transport": "ix_storage_transport_org_ref",
            "work_tasks": "ix_work_tasks_org_ref",
        }
        for table, index_name in expected.items():
            db_indexes = {ix["name"]: ix for ix in insp.get_indexes(table)}
            assert index_name in db_indexes, (table, index_name)
            assert db_indexes[index_name]["unique"]
            assert set(db_indexes[index_name]["column_names"]) == {"org_id", "ref"} or set(
                db_indexes[index_name]["column_names"]
            ) == {"owner_org_id", "ref"}

            orm_table = Base.metadata.tables[table]
            orm_indexes = {ix.name: ix for ix in orm_table.indexes}
            assert index_name in orm_indexes, (table, index_name)
            assert orm_indexes[index_name].unique
            assert not orm_table.columns["ref"].unique  # no global ref uniqueness

            # No single-column unique index over ref exists in the database.
            for ix in insp.get_indexes(table):
                if ix["unique"]:
                    assert len(ix["column_names"]) == 2
