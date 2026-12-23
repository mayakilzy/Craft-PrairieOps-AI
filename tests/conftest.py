"""Shared pytest fixtures: temp databases, migrations and API clients.

All tests run offline against temporary SQLite databases; no external
services, accounts or network are required (specs/QA.md §2).
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import pytest
from fastapi.testclient import TestClient

from api.app.config import Settings
from api.app.main import create_app


@pytest.fixture(autouse=True)
def _clear_injected_clock():
    """The demo clock is process-global: never leak an injected time into
    the next test, whatever happened above."""
    from api.app import clock

    yield
    clock.clear()


def run_migrations(database_url: str) -> None:
    """Apply migrations to the given URL using the real alembic stack."""
    import os

    os.environ["PRAIRIEOPS_DATABASE_URL"] = database_url
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    command.upgrade(cfg, "head")


@pytest.fixture
def temp_db_url(tmp_path, monkeypatch) -> str:
    """A per-test SQLite database URL (also exported for subprocesses)."""
    url = f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setenv("PRAIRIEOPS_DATABASE_URL", url)
    return url


@pytest.fixture
def migrated_db(temp_db_url) -> str:
    """Database URL with migrations applied (no seed)."""
    run_migrations(temp_db_url)
    return temp_db_url


@pytest.fixture
def seeded_db(migrated_db) -> str:
    """Database URL migrated + seeded from the demo fixture."""
    from api.app.db import create_session_factory
    from api.app.modules.demo.seeding import seed_database
    from api.app.paths import repo_root

    factory = create_session_factory(database_url=migrated_db)
    with factory() as session:
        seed_database(session, repo_root())
        session.commit()
    return migrated_db


def make_client(database_url: str, **settings_overrides) -> TestClient:
    app = create_app(Settings(database_url=database_url, **settings_overrides))
    return TestClient(app, raise_server_exceptions=False)


def login(client: TestClient, ref: str, password: str | None = None) -> dict:
    """Sign in a seeded demo persona; return the CSRF header for mutations."""
    payload = {"ref": ref, "password": password or f"demo-{ref}"}
    res = client.post("/api/v1/auth/login", json=payload)
    assert res.status_code == 200, f"login {ref} failed: {res.text[:300]}"
    token = client.cookies.get("prairieops_csrf")
    assert token, "login must set the CSRF cookie"
    return {"X-CSRF-Token": token}


@pytest.fixture
def client(migrated_db) -> TestClient:
    """API client against a migrated, unseeded database."""
    return make_client(migrated_db)


@pytest.fixture
def seeded_client(seeded_db) -> TestClient:
    """API client against a migrated and seeded demo database."""
    return make_client(seeded_db)


@pytest.fixture
def operator_client(seeded_db) -> TestClient:
    """Demo operator: a platform-admin session on the seeded demo database.

    Review-01 Task 2: demo environment operations (reset, clock) require the
    demo.manage permission; tests use this client for them.
    """
    client = make_client(seeded_db)
    login(client, "U_PLATFORM")
    return client
