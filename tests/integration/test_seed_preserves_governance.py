"""Seed vs reset governance behavior (review-01 Task 5, extended review-02 Task 1).

The ordinary seed command (scripts/seed.py) must not silently undo team
management or credential changes, must never relabel non-synthetic records
matched by a fixture reference, and must refuse rather than partially run
when fixture references conflict with other-origin data. Reset — a separate,
guarded operation — is the only path back to fixture defaults.
"""

import subprocess
import sys

from conftest import REPO_ROOT, login, make_client


def _seed_result(database_url: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "seed.py")],
        check=False,
        capture_output=True,
        text=True,
        env={"PRAIRIEOPS_DATABASE_URL": database_url, "PATH": "/usr/bin:/bin"},
        cwd=REPO_ROOT,
    )


def _run_seed(database_url: str) -> None:
    result = _seed_result(database_url)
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


def _foreign_row_count(database_url: str) -> tuple[int, int]:
    """(organizations with non-synthetic origin, total org count)."""
    from api.app.db import create_session_factory
    from api.app.modules.governance.models import Organization

    factory = create_session_factory(database_url=database_url)
    with factory() as session:
        orgs = list(session.query(Organization))
        foreign = [o for o in orgs if o.origin != "SYNTHETIC"]
        return len(foreign), len(orgs)


def test_seed_refuses_conflicting_fixture_reference(migrated_db):
    """Review-02 Task 1: a fixture reference that collides with a
    non-synthetic record refuses the whole seed run; the existing record is
    neither relabeled nor overwritten, and no demo rows are added."""
    from api.app.db import create_session_factory
    from api.app.modules.demo.seeding import read_seed_marker
    from api.app.modules.governance.models import AppUser, Organization

    factory = create_session_factory(database_url=migrated_db)
    with factory() as session:
        session.add(
            Organization(
                id="real-org-farm-a",
                ref="FARM_A",  # collides with a fixture organization ref
                org_type="FARM",
                display_name="A Real Farm A",
                demo_mode=False,
                origin="CONSENTED",
            )
        )
        session.commit()

    result = _seed_result(migrated_db)
    assert result.returncode == 1
    assert "conflicting_fixture_reference" in result.stderr
    assert "FARM_A" in result.stderr

    with factory() as session:
        org = session.query(Organization).filter_by(ref="FARM_A").one()
        assert org.origin == "CONSENTED"  # never relabeled
        assert org.display_name == "A Real Farm A"  # never overwritten
        assert read_seed_marker(session) is None  # nothing was seeded
        # No synthetic users were attached to the foreign organization:
        assert session.query(AppUser).filter(AppUser.origin == "SYNTHETIC").count() == 0


def test_seed_refuses_conflicting_user_reference(migrated_db):
    """The same fail-closed rule for user and membership references."""
    from api.app.db import create_session_factory
    from api.app.modules.governance.models import AppUser

    factory = create_session_factory(database_url=migrated_db)
    with factory() as session:
        session.add(
            AppUser(
                id="real-user-owner",
                ref="U_FARM_A_OWNER",  # collides with a fixture persona
                display_name="The Real Owner",
                origin="CONSENTED",
            )
        )
        session.commit()

    result = _seed_result(migrated_db)
    assert result.returncode == 1
    assert "conflicting_fixture_reference" in result.stderr

    with factory() as session:
        user = session.query(AppUser).filter_by(ref="U_FARM_A_OWNER").one()
        assert user.origin == "CONSENTED"
        assert user.display_name == "The Real Owner"
        assert user.password_hash is None  # no demo credentials injected


def test_pure_demo_seed_still_works(seeded_db):
    """Guard against over-refusal: the pure demo database re-seeds cleanly."""
    _run_seed(seeded_db)
    foreign, total = _foreign_row_count(seeded_db)
    assert foreign == 0 and total == 6
