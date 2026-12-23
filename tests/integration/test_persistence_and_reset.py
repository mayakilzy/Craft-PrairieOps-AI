"""Persistence tests: durability across app restart and idempotent reseed (P00-T03).

Both the in-process seeding function and the real scripts/seed.py CLI are
exercised against a temporary database. Since P01 the farm listing is
authenticated, so reads go through a signed-in demo persona.
"""

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT, login, make_client


def read_first_field_id(database_url: str) -> str:
    client = make_client(database_url)
    login(client, "U_FARM_A_OWNER")
    items = client.get("/api/v1/farm/fields").json()["items"]
    assert items, "expected seeded fields"
    return items[0]["id"]


def test_record_survives_app_restart(seeded_db):
    """A brand-new app instance (new engine/process state) reads the same rows."""
    id_before = read_first_field_id(seeded_db)
    id_after = read_first_field_id(seeded_db)
    assert id_before == id_after


def test_upgrade_from_p01_0002_history(tmp_path):
    """Upgrade path from a real P01-era database: a p01_0002 database
    (organizations, users, fields, a legacy idempotency-keyed grant) runs
    `alembic upgrade head` — p01_0003 re-scopes idempotency keys, p02_0004
    adds the twin tables and backfills computed acreage from the stored
    geometry — with no data loss.

    The P01-era rows are inserted directly (the current seeder requires the
    head schema), which also mirrors a real legacy database more closely
    than re-running today's seed.
    """
    import os
    from datetime import UTC, datetime

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    from api.app.db import create_session_factory
    from api.app.modules.governance.models import ConsentGrant

    url = f"sqlite:///{tmp_path / 'upgrade.db'}"
    os.environ["PRAIRIEOPS_DATABASE_URL"] = url
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))

    command.upgrade(cfg, "p01_0002")  # existing P01 history, pre-review-01
    factory = create_session_factory(database_url=url)
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO organizations (id, ref, org_type, display_name, demo_mode, "
                "origin, created_at, updated_at) VALUES "
                "('org-a', 'FARM_A', 'FARM', 'Legacy Farm A', 1, 'SYNTHETIC', "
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
                "INSERT INTO app_users (id, ref, display_name, password_hash, origin, "
                "created_at, updated_at) VALUES ('user-1', 'U_LEGACY', 'Legacy Owner', "
                "'x', 'SYNTHETIC', '2026-12-01 00:00:00', '2026-12-01 00:00:00')"
            )
        )
        geometry = (
            '{"type": "Polygon", "coordinates": [[[-106.7, 52.0], [-106.69, 52.0], '
            "[-106.69, 52.005], [-106.7, 52.005], [-106.7, 52.0]]]}"
        )
        session.execute(
            text(
                "INSERT INTO fields (id, ref, owner_org_id, season_id, name, crop_code, "
                "declared_area_ac, area_source, geometry_json, origin, created_at, updated_at) "
                "VALUES ('field-1', 'LEGACY_F1', 'org-a', 'season-1', 'Legacy Field', "
                "'WHEAT', 80.0, 'DECLARED', :geometry, 'SYNTHETIC', "
                "'2026-12-01 00:00:00', '2026-12-01 00:00:00')"
            ),
            {"geometry": geometry},
        )
        session.execute(
            text(
                "INSERT INTO memberships (id, user_id, org_id, role, is_active, origin, "
                "created_at, updated_at) VALUES ('member-1', 'user-1', 'org-a', "
                "'FARM_OWNER', 1, 'SYNTHETIC', '2026-12-01 00:00:00', '2026-12-01 00:00:00')"
            )
        )
        session.add(
            ConsentGrant(
                id="legacy-grant-0001",
                owner_org_id="org-a",
                purpose="SERVICE",
                data_scope_json=(
                    '{"field_refs": ["LEGACY_F1"], "categories": ["request_summary"]}'
                ),
                effective_at=datetime.now(UTC),
                state_version=1,
                idempotency_key="legacy-key",
                created_by_user_id="user-1",
            )
        )
        session.commit()

    command.upgrade(cfg, "head")  # p01_0003 then p02_0004 run here

    with factory() as session:
        grant = session.get(ConsentGrant, "legacy-grant-0001")
        assert grant is not None and grant.idempotency_key == "legacy-key"
        # The p02_0004 backfill computed the legacy field's acreage from
        # its stored geometry (declared 80, geometry ~94 ac → review):
        row = session.execute(
            text(
                "SELECT declared_area_ac, computed_area_ac, area_comparison, state "
                "FROM fields WHERE id = 'field-1'"
            )
        ).one()
        assert float(row.declared_area_ac) == 80.0
        assert 90.0 < float(row.computed_area_ac) < 100.0
        assert row.area_comparison == "REVIEW_REQUIRED"
        assert row.state == "ACTIVE"


def test_seed_script_is_idempotent(seeded_db):
    """P00-T03: re-running scripts/seed.py does not duplicate records."""
    env = {"PRAIRIEOPS_DATABASE_URL": seeded_db, "PATH": "/usr/bin:/bin"}
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "seed.py")],
        check=False,
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stderr

    client = make_client(seeded_db)
    login(client, "U_FARM_A_OWNER")
    body = client.get("/api/v1/farm/fields").json()
    assert body["meta"]["count"] == 2  # farm A still has exactly two fields
    personas = client.get("/api/v1/demo/personas").json()["items"]
    assert len(personas) == 12  # still exactly twelve personas


def test_reset_script_refused_outside_demo_mode(seeded_db):
    """P00-T06: the CLI reset refuses to run when DEMO_MODE is disabled."""
    env = {
        "PRAIRIEOPS_DATABASE_URL": seeded_db,
        "PRAIRIEOPS_DEMO_MODE": "false",
        "PATH": "/usr/bin:/bin",
    }
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "reset_demo.py")],
        check=False,
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 1
    assert "refused" in result.stderr

    # Data untouched after the refused reset (counted directly in the DB,
    # because demo persona login is disabled in non-demo mode by design):
    from api.app.db import create_session_factory
    from api.app.modules.farm.models import Field

    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        assert len(list(session.query(Field))) == 3


def test_reset_script_reseeds_demo_database(seeded_db):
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

    client = make_client(seeded_db)
    login(client, "U_FARM_A_OWNER")
    body = client.get("/api/v1/farm/fields").json()
    assert body["meta"]["count"] == 2


def test_no_secrets_in_env_example():
    """P00-T06: the committed environment template contains no credentials."""
    text = (Path(REPO_ROOT) / "env.example").read_text()
    lowered = text.lower()
    for secret_token in ("password", "secret", "api_key", "token=", "private_key"):
        assert secret_token not in lowered, f"env.example must not contain {secret_token}"
