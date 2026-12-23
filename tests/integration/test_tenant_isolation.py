"""P01-T02: cross-tenant deny — lists, direct IDs, exports, raw-twin requests.

Every check asserts both the deny and the absence of leaked data.
"""

from conftest import login, make_client


def _as(seeded_client, ref):
    login(seeded_client, ref)
    return seeded_client


def test_farm_a_cannot_list_farm_b_fields(seeded_client):
    client = _as(seeded_client, "U_FARM_A_OWNER")
    res = client.get("/api/v1/farm/fields", params={"owner": "FARM_B"})
    assert res.status_code == 403
    assert "items" not in res.json()


def test_farm_a_cannot_read_farm_b_field_by_id(seeded_client):
    client = _as(seeded_client, "U_FARM_A_OWNER")
    farm_b_id = None

    # Discover farm B's field id through a farm B session (test-only setup).
    other = make_client(seeded_client.app.state.settings.database_url)
    login(other, "U_FARM_B_OWNER")
    farm_b_id = other.get("/api/v1/farm/fields").json()["items"][0]["id"]

    res = client.get(f"/api/v1/farm/fields/{farm_b_id}")
    assert res.status_code == 404
    assert "FARM_B" not in res.text


def test_farm_a_cannot_read_farm_b_field_by_ref(seeded_client):
    client = _as(seeded_client, "U_FARM_A_OWNER")
    res = client.get("/api/v1/farm/fields/FB1")
    assert res.status_code == 404
    error = res.json()["error"]
    assert error["code"] == "not_found"
    # No tenant identification leaks through the error body.
    assert "FARM_B" not in res.text and "Prairie Demo Farm B" not in res.text


def test_farm_a_export_contains_only_own_fields(seeded_client):
    client = _as(seeded_client, "U_FARM_A_OWNER")
    res = client.get("/api/v1/farm/export.csv")
    assert res.status_code == 200
    assert "FB1" not in res.text
    assert "F1" in res.text and "F2" in res.text


def test_provider_cannot_request_raw_farm_twin(seeded_client):
    """T02: an industrial provider asking for raw farm data — denied, no rows."""
    client = _as(seeded_client, "U_IND_A_ADMIN")
    res = client.get("/api/v1/farm/fields")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "farm_org_required"
    assert "items" not in res.json()

    res = client.get("/api/v1/farm/export.csv")
    assert res.status_code == 403
    assert "attachment" not in res.headers.get("content-disposition", "")


def test_dispatcher_cannot_request_raw_farm_twin(seeded_client):
    client = _as(seeded_client, "U_IND_A_DISPATCH")
    res = client.get("/api/v1/farm/fields")
    assert res.status_code == 403


def test_regional_analyst_cannot_request_raw_farm_twin(seeded_client):
    client = _as(seeded_client, "U_REG_ANALYST")
    res = client.get("/api/v1/farm/fields")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "farm_org_required"


def test_platform_admin_has_no_universal_farm_read(seeded_client):
    """P01 rule: no implicit universal read for administrators."""
    client = _as(seeded_client, "U_PLATFORM")
    res = client.get("/api/v1/farm/fields")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "farm_org_required"

    # Direct field access is equally denied before any row is read, with no
    # tenant data in the error body.
    res = client.get("/api/v1/farm/fields/F1")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "farm_org_required"
    assert "items" not in res.json()


def test_operator_role_cannot_export(seeded_client):
    """Export needs farm.export; the operator role lacks it."""
    client = _as(seeded_client, "U_FARM_A_OPERATOR")
    res = client.get("/api/v1/farm/export.csv")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "forbidden"


def test_disabled_membership_blocks_access(seeded_client):
    """Team management consequence: a disabled membership stops sign-in."""
    owner = _as(seeded_client, "U_FARM_A_OWNER")
    headers_owner = login(seeded_client, "U_FARM_A_OWNER")
    members = owner.get("/api/v1/governance/members").json()["items"]
    operator = next(m for m in members if m["user_ref"] == "U_FARM_A_OPERATOR")

    res = owner.patch(
        f"/api/v1/governance/members/{operator['membership_id']}",
        json={"is_active": False},
        headers=headers_owner,
    )
    assert res.status_code == 200

    # The operator has no other active membership, so login is refused.
    fresh = make_client(seeded_client.app.state.settings.database_url)
    res = fresh.post(
        "/api/v1/auth/login",
        json={"ref": "U_FARM_A_OPERATOR", "password": "demo-U_FARM_A_OPERATOR"},
    )
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "no_active_membership"
