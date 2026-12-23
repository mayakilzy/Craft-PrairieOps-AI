"""Review-01 Task 5: seeding preserves governance changes; reset restores.

The ordinary seed command (scripts/seed.py) must not silently undo team
management or credential changes, while still initializing missing fixture
records. Reset — a separate, guarded operation — is the only path back to
fixture defaults.
"""

import subprocess
import sys

from conftest import REPO_ROOT, login, make_client


def _run_seed(database_url: str) -> None:
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "seed.py")],
        check=False,
        capture_output=True,
        text=True,
        env={"PRAIRIEOPS_DATABASE_URL": database_url, "PATH": "/usr/bin:/bin"},
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stderr


def _run_reset(database_url: str) -> None:
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "reset_demo.py")],
        check=False,
        capture_output=True,
        text=True,
        env={"PRAIRIEOPS_DATABASE_URL": database_url, "PATH": "/usr/bin:/bin"},
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stderr


def _members(client):
    return client.get("/api/v1/governance/members").json()["items"]


def test_seed_preserves_disabled_membership_and_modified_role(seeded_db):
    """Disable a member and change a role, re-seed, and nothing is undone."""
    client = make_client(seeded_db)
    headers = login(client, "U_FARM_A_OWNER")
    members = _members(client)
    operator = next(m for m in members if m["user_ref"] == "U_FARM_A_OPERATOR")

    res = client.patch(
        f"/api/v1/governance/members/{operator['membership_id']}",
        json={"role": "FARM_ADVISOR", "is_active": False},
        headers=headers,
    )
    assert res.status_code == 200

    _run_seed(seeded_db)

    fresh = make_client(seeded_db)
    login(fresh, "U_FARM_A_OWNER")
    current = _members(fresh)
    operator_after = next(m for m in current if m["user_ref"] == "U_FARM_A_OPERATOR")
    assert operator_after["role"] == "FARM_ADVISOR"
    assert operator_after["is_active"] is False


def test_seed_preserves_changed_credentials(seeded_db):
    """A replaced password hash survives re-seeding."""
    from api.app.db import create_session_factory
    from api.app.modules.governance.models import AppUser
    from api.app.security import hash_password, verify_password

    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        user = session.query(AppUser).filter_by(ref="U_FARM_A_MANAGER").one()
        user.password_hash = hash_password("custom-secret-2026")
        session.commit()

    _run_seed(seeded_db)

    with factory() as session:
        user = session.query(AppUser).filter_by(ref="U_FARM_A_MANAGER").one()
        assert verify_password("custom-secret-2026", user.password_hash)
        assert not verify_password("demo-U_FARM_A_MANAGER", user.password_hash)


def test_seed_initializes_missing_records(seeded_db):
    """A deleted membership is re-created with its fixture role."""
    from api.app.db import create_session_factory
    from api.app.modules.governance.models import AppUser, Membership

    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        user = session.query(AppUser).filter_by(ref="U_FARM_A_ADVISOR").one()
        session.query(Membership).filter_by(user_id=user.id).delete()
        session.commit()

    _run_seed(seeded_db)

    client = make_client(seeded_db)
    login(client, "U_FARM_A_OWNER")
    advisor = next(m for m in _members(client) if m["user_ref"] == "U_FARM_A_ADVISOR")
    assert advisor["role"] == "FARM_ADVISOR"
    assert advisor["is_active"] is True


def test_reset_restores_fixture_defaults(seeded_db):
    """Reset (the separate, guarded path) re-enables and restores roles."""
    client = make_client(seeded_db)
    headers = login(client, "U_FARM_A_OWNER")
    operator = next(m for m in _members(client) if m["user_ref"] == "U_FARM_A_OPERATOR")
    res = client.patch(
        f"/api/v1/governance/members/{operator['membership_id']}",
        json={"is_active": False},
        headers=headers,
    )
    assert res.status_code == 200

    _run_reset(seeded_db)

    fresh = make_client(seeded_db)
    login(fresh, "U_FARM_A_OWNER")
    operator_after = next(m for m in _members(fresh) if m["user_ref"] == "U_FARM_A_OPERATOR")
    assert operator_after["role"] == "FARM_OPERATOR"
    assert operator_after["is_active"] is True
