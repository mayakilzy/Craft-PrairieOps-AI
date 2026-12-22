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
