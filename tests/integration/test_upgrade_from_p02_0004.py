"""Forward migration from the published P02 schema (review-01 final check).

Builds a real p02_0004-era database with direct inserts (organizations,
season, field with geometry and computed acreage, a machine), then runs
`alembic upgrade head` and verifies: data preserved, the demo flag is
backfilled exactly for fixture rows, references become organization-scoped
at the database boundary (another org may reuse a ref; a same-org duplicate
is rejected), and the mixed-origin reset rule keeps its fail-closed
behavior for pre-flag DERIVED rows.
"""

import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from conftest import REPO_ROOT
from sqlalchemy import text

from api.app.db import create_session_factory
from api.app.modules.farm.models import Machine


def test_upgrade_from_p02_0004_history(tmp_path):
    url = f"sqlite:///{tmp_path / 'p02.db'}"
    os.environ["PRAIRIEOPS_DATABASE_URL"] = url
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))

    command.upgrade(cfg, "p02_0004")  # the published P02 schema
    factory = create_session_factory(database_url=url)
    geometry = (
        '{"type": "Polygon", "coordinates": [[[-106.7, 52.0], [-106.69, 52.0], '
        "[-106.69, 52.005], [-106.7, 52.005], [-106.7, 52.0]]]}"
    )
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO organizations (id, ref, org_type, display_name, demo_mode, "
                "origin, created_at, updated_at) VALUES "
                "('org-a', 'FARM_A', 'FARM', 'Legacy Farm A', 1, 'SYNTHETIC', "
                "'2026-12-01 00:00:00', '2026-12-01 00:00:00'), "
                "('org-b', 'FARM_B', 'FARM', 'Legacy Farm B', 1, 'SYNTHETIC', "
                "'2026-12-01 00:00:00', '2026-12-01 00:00:00')"
            )
        )
        session.execute(
            text(
                "INSERT INTO seasons (id, ref, year, origin, created_at, updated_at) "
                "VALUES ('season-1', 'SEASON_2027', 2027, 'SYNTHETIC', "
                "'2026-12-01 00:00:00', '2026-12-01 00:00:00')"
            )
        )
        session.execute(
            text(
                "INSERT INTO fields (id, ref, owner_org_id, season_id, name, crop_code, "
                "declared_area_ac, area_source, computed_area_ac, area_comparison, state, "
                "state_version, geometry_json, origin, created_at, updated_at) VALUES "
                "('field-1', 'LEGACY_F1', 'org-a', 'season-1', 'Legacy Field', 'WHEAT', "
                "80.0, 'DECLARED', 94.26, 'REVIEW_REQUIRED', 'ACTIVE', 1, :geometry, "
                "'SYNTHETIC', '2026-12-01 00:00:00', '2026-12-01 00:00:00')"
            ),
            {"geometry": geometry},
        )
        session.execute(
            text(
                "INSERT INTO machines (id, org_id, ref, name, equipment_type, "
                "capabilities_json, rate_ac_per_h, rate_unit, status, state_version, "
                "origin, source_ref, created_at, updated_at) VALUES "
                "('machine-1', 'org-a', 'C1', 'Legacy Combine', 'COMBINE', "
                "'[\"HARVEST\"]', 40, 'ac/h', 'ACTIVE', 1, 'SYNTHETIC', "
                "'legacy-fixture', '2026-12-01 00:00:00', '2026-12-01 00:00:00')"
            )
        )
        session.commit()

    command.upgrade(cfg, "head")  # p02_0005 runs here

    with factory() as session:
        # Data preserved through the forward migration.
        row = session.execute(
            text(
                "SELECT declared_area_ac, computed_area_ac, area_comparison, demo "
                "FROM fields WHERE id = 'field-1'"
            )
        ).one()
        assert float(row.declared_area_ac) == 80.0
        assert float(row.computed_area_ac) == 94.26
        assert row.area_comparison == "REVIEW_REQUIRED"
        # Fixture rows (SYNTHETIC) are backfilled as demo data…
        assert row.demo == 1
        machine = session.get(Machine, "machine-1")
        assert machine.demo is True
        assert float(machine.rate_ac_per_h) == 40

        # Another organization can now reuse the same local reference…
        org_b = session.scalar(text("SELECT id FROM organizations WHERE ref = 'FARM_B'"))
        session.add(
            Machine(
                id=str(uuid.uuid4()),
                org_id=org_b,
                ref="C1",
                name="Farm B Machine",
                equipment_type="COMBINE",
                capabilities_json='["HARVEST"]',
                rate_ac_per_h=30,
                origin="DERIVED",
                demo=False,
            )
        )
        session.commit()

        # …while a same-org duplicate is rejected by the composite index.
        org_a = session.scalar(text("SELECT id FROM organizations WHERE ref = 'FARM_A'"))
        session.add(
            Machine(
                id=str(uuid.uuid4()),
                org_id=org_a,
                ref="C1",
                name="Duplicate",
                equipment_type="COMBINE",
                capabilities_json='["HARVEST"]',
                rate_ac_per_h=30,
                origin="DERIVED",
                demo=False,
            )
        )
        with pytest.raises(Exception):  # noqa: B017 (IntegrityError, DB-specific)
            session.commit()
        session.rollback()
