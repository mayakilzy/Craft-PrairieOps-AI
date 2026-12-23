"""P01-T01: login as each seed persona, org switching, logout, session states.

Also covers CSRF enforcement, session expiry via the injected clock, demo
login disabled outside demo mode, and honest error messages that never
reveal whether an account exists.
"""

from conftest import login, make_client

ALL_PERSONAS = [
    "U_FARM_A_OWNER",
    "U_FARM_A_MANAGER",
    "U_FARM_A_OPERATOR",
    "U_FARM_A_ADVISOR",
    "U_FARM_B_OWNER",
    "U_IND_A_ADMIN",
    "U_IND_A_DISPATCH",
    "U_IND_A_ANALYST",
    "U_IND_B_ADMIN",
    "U_REG_ANALYST",
    "U_REG_ADMIN",
    "U_PLATFORM",
]


def test_every_persona_can_login(seeded_client):
    """T01: each of the 12 seeded personas signs in with valid demo credentials."""
    for ref in ALL_PERSONAS:
        fresh = seeded_client  # one client is fine; login replaces the session
        login(fresh, ref)
        me = fresh.get("/api/v1/auth/me")
        assert me.status_code == 200, (ref, me.text[:200])
        body = me.json()
        assert body["user"]["ref"] == ref
        assert body["org"]["ref"] and body["role"]
        assert body["permissions"]
        assert any(m["active"] for m in body["memberships"])


def test_login_wrong_password_is_generic_401(seeded_client):
    res = seeded_client.post(
        "/api/v1/auth/login", json={"ref": "U_FARM_A_OWNER", "password": "wrong"}
    )
    assert res.status_code == 401
    error = res.json()["error"]
    assert error["code"] == "invalid_credentials"
    # No hint about which part was wrong:
    assert "user" not in error.get("details", {}) if error.get("details") else True


def test_login_unknown_user_same_generic_401(seeded_client):
    res = seeded_client.post("/api/v1/auth/login", json={"ref": "U_NOBODY", "password": "whatever"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_credentials"


def test_me_requires_session(seeded_client):
    assert seeded_client.get("/api/v1/auth/me").status_code == 401


def test_logout_invalidates_session(seeded_client):
    """T01: after logout the old session cookie no longer works."""
    headers = login(seeded_client, "U_FARM_A_OWNER")
    assert seeded_client.get("/api/v1/farm/fields").status_code == 200

    res = seeded_client.post("/api/v1/auth/logout", headers=headers)
    assert res.status_code == 200
    assert seeded_client.get("/api/v1/farm/fields").status_code == 401


def test_switch_org_without_membership_is_denied(seeded_client):
    """T01: switching to an org the user does not belong to is denied."""
    headers = login(seeded_client, "U_FARM_A_OWNER")
    res = seeded_client.post("/api/v1/auth/switch-org", json={"org_id": "FARM_B"}, headers=headers)
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "forbidden"
    # Still on the original org:
    assert seeded_client.get("/api/v1/auth/me").json()["org"]["ref"] == "FARM_A"


def test_switch_org_to_unknown_is_denied_without_leak(seeded_client):
    headers = login(seeded_client, "U_FARM_A_OWNER")
    res = seeded_client.post(
        "/api/v1/auth/switch-org", json={"org_id": "ORG_DOES_NOT_EXIST"}, headers=headers
    )
    assert res.status_code == 403
    assert "ORG_DOES_NOT_EXIST" not in res.json()["error"].get("details", {}).__str__()


def test_csrf_required_for_mutations(seeded_client):
    """A mutation without the CSRF header is rejected even with a session."""
    login(seeded_client, "U_FARM_A_OWNER")
    res = seeded_client.post("/api/v1/auth/switch-org", json={"org_id": "FARM_A"})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "csrf_invalid"


def test_csrf_mismatch_is_rejected(seeded_client):
    login(seeded_client, "U_FARM_A_OWNER")
    res = seeded_client.post(
        "/api/v1/auth/switch-org",
        json={"org_id": "FARM_A"},
        headers={"X-CSRF-Token": "forged"},
    )
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "csrf_invalid"


def test_session_expiry_by_clock(seeded_client, operator_client):
    """T04 helper semantics: an expired session stops working immediately."""
    login(seeded_client, "U_FARM_A_OWNER")
    assert seeded_client.get("/api/v1/farm/fields").status_code == 200

    # The demo clock is an environment operation: only the demo operator
    # (platform admin) may inject it (review-01 Task 2).
    csrf_headers = {"X-CSRF-Token": operator_client.cookies.get("prairieops_csrf")}
    res = operator_client.post(
        "/api/v1/demo/clock", json={"now": "2030-01-01T00:00:00+00:00"}, headers=csrf_headers
    )
    assert res.status_code == 200
    try:
        res = seeded_client.get("/api/v1/farm/fields")
        assert res.status_code == 401
        assert res.json()["error"]["code"] == "session_invalid"
    finally:
        # The time jump expired the operator's session too (honest clock
        # semantics); re-sign-in under the new time, then restore it.
        login(operator_client, "U_PLATFORM")
        operator_client.delete(
            "/api/v1/demo/clock",
            headers={"X-CSRF-Token": operator_client.cookies.get("prairieops_csrf")},
        )


def test_logout_requires_csrf(seeded_client):
    """Review-01 Task 6: logout is a state change — CSRF applies."""
    login(seeded_client, "U_FARM_A_OWNER")
    res = seeded_client.post("/api/v1/auth/logout")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "csrf_invalid"
    # The session is still valid after the rejected forged logout:
    assert seeded_client.get("/api/v1/auth/me").status_code == 200


def test_demo_session_rejected_outside_demo_mode(seeded_db):
    """Review-01 Task 2/6: existing demo sessions do not survive leaving demo mode."""
    demo_app_client = make_client(seeded_db, demo_mode=True)
    headers = login(demo_app_client, "U_FARM_A_OWNER")
    assert demo_app_client.get("/api/v1/farm/fields").status_code == 200

    # Same database, demo mode disabled: the synthetic-user session is gone.
    strict_client = make_client(seeded_db, demo_mode=False)
    strict_client.cookies.update(demo_app_client.cookies)
    res = strict_client.get("/api/v1/farm/fields")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "session_invalid"
    # And no mutation is possible either (CSRF token alone is not a session):
    assert strict_client.post("/api/v1/auth/switch-org", json={}, headers=headers).status_code in (
        401,
        403,
    )


def test_session_cookie_flags_follow_environment(seeded_db):
    """Secure attribute appears outside the local dev environment (Task 6)."""
    dev_client = make_client(seeded_db, env="dev")
    res = dev_client.post(
        "/api/v1/auth/login",
        json={"ref": "U_FARM_A_OWNER", "password": "demo-U_FARM_A_OWNER"},
    )
    raw = "; ".join(v for k, v in res.headers.items() if k.lower() == "set-cookie")
    assert "prairieops_session" in raw and "HttpOnly" in raw
    assert "Secure" not in raw  # local dev stays plain HTTP for e2e runs

    prod_client = make_client(seeded_db, env="production")
    res = prod_client.post(
        "/api/v1/auth/login",
        json={"ref": "U_FARM_A_OWNER", "password": "demo-U_FARM_A_OWNER"},
    )
    raw = "; ".join(v for k, v in res.headers.items() if k.lower() == "set-cookie")
    assert "prairieops_session" in raw and "HttpOnly" in raw and "Secure" in raw


def test_demo_login_disabled_outside_demo_mode(seeded_db):
    """T06: demo persona authentication is confined to demo mode."""
    client = make_client(seeded_db, demo_mode=False)
    res = client.post(
        "/api/v1/auth/login",
        json={"ref": "U_FARM_A_OWNER", "password": "demo-U_FARM_A_OWNER"},
    )
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "demo_disabled"


def test_session_cookie_is_httponly(seeded_client):
    res = seeded_client.post(
        "/api/v1/auth/login",
        json={"ref": "U_FARM_A_OWNER", "password": "demo-U_FARM_A_OWNER"},
    )
    raw = "; ".join(v for k, v in res.headers.items() if k.lower() == "set-cookie")
    assert "prairieops_session" in raw
    assert "HttpOnly" in raw
    # The CSRF cookie is intentionally readable by the SPA:
    assert "prairieops_csrf" in raw
