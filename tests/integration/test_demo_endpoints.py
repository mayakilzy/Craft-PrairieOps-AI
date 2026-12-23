"""Integration tests for demo personas, demo status, clock and the guarded reset.

Review-01 Task 2: demo environment operations (reset, clock injection) are
confined to the demo operator (platform admin, `demo.manage`), require CSRF
for state changes, and never touch non-synthetic data. Persona listing is a
demo-mode sign-in helper that exposes SYNTHETIC users only.
"""

from conftest import login, make_client


def _op_headers(operator_client):
    return {"X-CSRF-Token": operator_client.cookies.get("prairieops_csrf")}


def test_personas_list_is_synthetic_and_explicit(seeded_client):
    res = seeded_client.get("/api/v1/demo/personas")
    assert res.status_code == 200
    body = res.json()
    assert len(body["items"]) == 12
    assert body["meta"]["origin"] == "SYNTHETIC"
    assert "demo mode" in body["meta"]["notice"]

    owner = next(p for p in body["items"] if p["ref"] == "U_FARM_A_OWNER")
    assert owner["display_name"].startswith("Prairie Demo Farm A")
    assert owner["memberships"][0]["role"] == "FARM_OWNER"
    assert owner["memberships"][0]["org_type"] == "FARM"
    # The demo login helper discloses the demo-only password pattern.
    assert owner["demo_password_hint"] == "demo-U_FARM_A_OWNER"


def test_personas_expose_only_synthetic_records(seeded_client, seeded_db):
    """Review-01 Task 2: a non-synthetic user must never appear in the helper."""
    from api.app.db import create_session_factory
    from api.app.modules.governance.models import AppUser

    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        session.add(
            AppUser(
                id="real-user-0001",
                ref="U_REAL_PERSON",
                display_name="Real Person",
                origin="CONSENTED",
            )
        )
        session.commit()

    items = seeded_client.get("/api/v1/demo/personas").json()["items"]
    refs = {p["ref"] for p in items}
    assert "U_REAL_PERSON" not in refs
    assert len(refs) == 12


def test_personas_hide_non_synthetic_memberships(seeded_client, seeded_db):
    """Review-02 Task 1: a synthetic persona's membership in a non-synthetic
    organization never appears — no org details leak through the helper."""
    from api.app.db import create_session_factory
    from api.app.modules.governance.models import AppUser, Membership, Organization

    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        real_org = Organization(
            id="real-org-9001",
            ref="REAL_COOP",
            org_type="REGIONAL",
            display_name="A Real Cooperative",
            demo_mode=False,
            origin="CONSENTED",
        )
        synthetic_owner = session.query(AppUser).filter_by(ref="U_FARM_A_OWNER").one()
        session.add(real_org)
        session.flush()
        session.add(
            Membership(
                id="real-membership-9001",
                user_id=synthetic_owner.id,
                org_id=real_org.id,
                role="REGIONAL_ADMIN",
                is_active=True,
                origin="CONSENTED",
            )
        )
        session.commit()

    body = seeded_client.get("/api/v1/demo/personas").json()
    text = seeded_client.get("/api/v1/demo/personas").text
    owner = next(p for p in body["items"] if p["ref"] == "U_FARM_A_OWNER")
    # The persona appears with its synthetic membership only…
    assert [m["org_ref"] for m in owner["memberships"]] == ["FARM_A"]
    # …and the non-synthetic organization is never mentioned anywhere.
    assert "REAL_COOP" not in text
    assert "A Real Cooperative" not in text


def test_personas_hide_non_synthetic_membership_rows(seeded_client, seeded_db):
    """Owner maintenance item (post-approval): the membership row itself
    must be synthetic. A non-synthetic membership between two synthetic
    records (real-flow user, demo org) stays hidden from the helper."""
    from api.app.db import create_session_factory
    from api.app.modules.governance.models import AppUser, Membership, Organization

    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        synthetic_org = session.query(Organization).filter_by(ref="FARM_B").one()
        synthetic_user = session.query(AppUser).filter_by(ref="U_FARM_A_OWNER").one()
        session.add(
            Membership(
                id="real-membership-9102",
                user_id=synthetic_user.id,
                org_id=synthetic_org.id,
                role="FARM_OPERATOR",
                is_active=True,
                origin="CONSENTED",  # non-synthetic membership row
            )
        )
        session.commit()

    owner = next(
        p
        for p in seeded_client.get("/api/v1/demo/personas").json()["items"]
        if p["ref"] == "U_FARM_A_OWNER"
    )
    # Both sides are synthetic, but the membership row is not — hidden:
    assert [m["org_ref"] for m in owner["memberships"]] == ["FARM_A"]


def test_personas_disabled_outside_demo_mode(seeded_db):
    """P01-T06: the demo auth helper route is disabled in non-demo mode."""
    client = make_client(seeded_db, demo_mode=False)
    res = client.get("/api/v1/demo/personas")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "demo_disabled"


def test_demo_status_reports_seed(seeded_client):
    res = seeded_client.get("/api/v1/demo/status")
    assert res.status_code == 200
    body = res.json()
    assert body["demo_mode"] is True
    assert body["seed"]["demo"] is True
    assert body["seed"]["counts"]["organizations"] == 6


def test_reset_works_for_demo_operator(seeded_client, operator_client):
    """Reset (operator-only) reseeds the demo database and clears sessions."""
    login(seeded_client, "U_FARM_A_OWNER")
    res = operator_client.post("/api/v1/demo/reset", headers=_op_headers(operator_client))
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "reset"
    assert body["result"]["counts"]["fields"] == 3

    # Sessions were wiped by the reset; a fresh login is required (honest state).
    res = seeded_client.get("/api/v1/farm/fields")
    assert res.status_code == 401
    login(seeded_client, "U_FARM_A_OWNER")
    fields = seeded_client.get("/api/v1/farm/fields").json()
    assert fields["meta"]["count"] == 2


def test_reset_requires_authentication_and_authorization(seeded_client):
    """Review-01 Task 2: unauthenticated or non-operator reset is refused."""
    unauth = make_client(seeded_client.app.state.settings.database_url)
    res = unauth.post("/api/v1/demo/reset")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "session_invalid"

    # Signed-in farm owner: authenticated but not a demo operator.
    headers = login(seeded_client, "U_FARM_A_OWNER")
    res = seeded_client.post("/api/v1/demo/reset", headers=headers)
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "forbidden"
    # Nothing was reset — the owner's own data is untouched:
    assert seeded_client.get("/api/v1/farm/fields").status_code == 200


def test_reset_requires_csrf(operator_client):
    res = operator_client.post("/api/v1/demo/reset")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "csrf_invalid"


def test_reset_refused_when_demo_mode_disabled(seeded_db):
    """P00-T06: reset is refused outside the demo environment, data untouched."""
    client = make_client(seeded_db, demo_mode=False)
    res = client.post("/api/v1/demo/reset")
    assert res.status_code == 403
    error = res.json()["error"]
    assert error["code"] == "demo_disabled"
    assert _count_fields(seeded_db) == 3


def test_reset_refused_when_database_not_demo_seeded(migrated_db):
    """P00-T06, updated for review-01: reset is refused on a database without
    the demo seed marker. Authentication now precedes the marker check (an
    anonymous caller gets 401 and learns nothing about the database), and
    the marker refusal itself is covered via the CLI below."""
    client = make_client(migrated_db)
    res = client.post("/api/v1/demo/reset")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "session_invalid"

    import subprocess
    import sys

    from conftest import REPO_ROOT

    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "reset_demo.py")],
        check=False,
        capture_output=True,
        text=True,
        env={
            "PRAIRIEOPS_DATABASE_URL": migrated_db,
            "PATH": "/usr/bin:/bin",
        },
        cwd=REPO_ROOT,
    )
    assert result.returncode == 1
    assert "not_demo_database" in result.stderr


def test_reset_refused_on_mixed_origin_database(seeded_client, operator_client, seeded_db):
    """Review-02 Task 1 (supersedes the review-01 behavior): reset on an
    accidentally mixed database is now REFUSED up front — fail closed —
    instead of attempting a selective deletion. Nothing is deleted and the
    non-synthetic rows stay exactly as they were."""
    from api.app.db import create_session_factory
    from api.app.modules.governance.models import AppUser, Membership, Organization

    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        real_org = Organization(
            id="real-org-0001",
            ref="REAL_ORG",
            org_type="FARM",
            display_name="A Real Farm",
            demo_mode=False,
            origin="CONSENTED",
        )
        real_user = AppUser(
            id="real-user-0002",
            ref="U_REAL_FARMER",
            display_name="Real Farmer",
            origin="CONSENTED",
        )
        session.add_all([real_org, real_user])
        session.flush()
        session.add(
            Membership(
                id="real-membership-0001",
                user_id=real_user.id,
                org_id=real_org.id,
                role="FARM_OWNER",
                is_active=True,
                origin="CONSENTED",
            )
        )
        session.commit()

    res = operator_client.post("/api/v1/demo/reset", headers=_op_headers(operator_client))
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "mixed_origin_database"

    # Refusal left everything untouched — demo and non-demo data alike.
    with factory() as session:
        assert session.get(Organization, "real-org-0001") is not None
        assert session.get(AppUser, "real-user-0002") is not None
        assert session.get(Membership, "real-membership-0001") is not None
        demo_org = session.query(Organization).filter_by(ref="FARM_A").one()
        assert demo_org.origin == "SYNTHETIC"
        assert _count_fields(seeded_db) == 3

    # The CLI shares the guard (equivalent safeguard):
    import subprocess
    import sys

    from conftest import REPO_ROOT

    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "reset_demo.py")],
        check=False,
        capture_output=True,
        text=True,
        env={"PRAIRIEOPS_DATABASE_URL": seeded_db, "PATH": "/usr/bin:/bin"},
        cwd=REPO_ROOT,
    )
    assert result.returncode == 1
    assert "mixed_origin_database" in result.stderr
    assert _count_fields(seeded_db) == 3


def _count_fields(database_url: str) -> int:
    from api.app.db import create_session_factory
    from api.app.modules.farm.models import Field

    factory = create_session_factory(database_url=database_url)
    with factory() as session:
        return len(list(session.query(Field)))


def test_demo_clock_operator_gated(seeded_client, operator_client):
    """Review-01 Task 2: clock read/injection is an operator operation."""
    unauth = make_client(seeded_client.app.state.settings.database_url)
    # Every clock route rejects unauthenticated callers.
    assert unauth.get("/api/v1/demo/clock").status_code == 401
    assert unauth.delete("/api/v1/demo/clock").status_code == 401
    res = unauth.post("/api/v1/demo/clock", json={"now": "2030-06-01T12:00:00+00:00"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "session_invalid"

    # Authenticated farm owner: no demo.manage permission.
    headers_owner = login(seeded_client, "U_FARM_A_OWNER")
    res = seeded_client.post(
        "/api/v1/demo/clock", json={"now": "2030-06-01T12:00:00+00:00"}, headers=headers_owner
    )
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "forbidden"

    # Operator without the CSRF header:
    res = operator_client.post("/api/v1/demo/clock", json={"now": "2030-06-01T12:00:00+00:00"})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "csrf_invalid"

    # Operator with CSRF: works; reading it back needs a fresh session
    # because the injected time also expires the current one (honest
    # clock semantics — the operator simply signs in again).
    op = _op_headers(operator_client)
    res = operator_client.post(
        "/api/v1/demo/clock", json={"now": "2030-06-01T12:00:00+00:00"}, headers=op
    )
    assert res.status_code == 200
    assert res.json()["injected"] is True
    login(operator_client, "U_PLATFORM")
    assert operator_client.get("/api/v1/demo/clock").json()["injected"] is True

    res = operator_client.delete("/api/v1/demo/clock", headers=_op_headers(operator_client))
    assert res.status_code == 200
    assert res.json()["injected"] is False
    assert not res.json()["clock_now"].startswith("2030-")


def test_demo_clock_rejects_naive_datetime(operator_client):
    res = operator_client.post(
        "/api/v1/demo/clock",
        json={"now": "2030-06-01T12:00:00"},
        headers=_op_headers(operator_client),
    )
    assert res.status_code == 422
    operator_client.delete("/api/v1/demo/clock", headers=_op_headers(operator_client))


def test_demo_clock_disabled_outside_demo_mode(seeded_db):
    client = make_client(seeded_db, demo_mode=False)
    res = client.post("/api/v1/demo/clock", json={"now": "2030-06-01T12:00:00+00:00"})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "demo_disabled"
