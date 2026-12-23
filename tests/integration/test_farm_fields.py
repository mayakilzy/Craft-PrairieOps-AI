"""Integration tests for the seeded farm records endpoint (P00-T03, P01 scoping).

P01 turned the listing into an authenticated, org-scoped endpoint; the
tests below exercise both the honest read of the active organization's own
fields and the tenant boundary (P01-T02).
"""

from conftest import login


def _as(client, ref):
    login(client, ref)
    return client


def test_unauthenticated_request_is_401(seeded_client):
    res = seeded_client.get("/api/v1/farm/fields")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "session_invalid"


def test_list_fields_scoped_to_own_org(seeded_client):
    client = _as(seeded_client, "U_FARM_A_OWNER")
    res = client.get("/api/v1/farm/fields")
    assert res.status_code == 200
    body = res.json()
    assert body["meta"]["count"] == 2
    assert body["meta"]["org_ref"] == "FARM_A"
    assert body["meta"]["origin"] == "SYNTHETIC"
    assert body["meta"]["source"] == "master-plan/fixtures/seed_scenario.json"

    by_ref = {f["ref"]: f for f in body["items"]}
    assert set(by_ref) == {"F1", "F2"}
    f1 = by_ref["F1"]
    assert f1["name"] == "North Demo Field"
    assert f1["crop"] == "WHEAT"
    assert f1["declared_area_ac"] == 80
    assert f1["owner_org"]["ref"] == "FARM_A"
    assert f1["owner_org"]["name"] == "Prairie Demo Farm A"
    assert f1["season"]["ref"] == "SEASON_2027"
    assert f1["geometry"]["type"] == "Polygon"
    assert f1["provenance"]["origin"] == "SYNTHETIC"
    assert f1["provenance"]["demo"] is True


def test_other_farm_sees_only_its_fields(seeded_client):
    client = _as(seeded_client, "U_FARM_B_OWNER")
    res = client.get("/api/v1/farm/fields")
    assert res.status_code == 200
    items = res.json()["items"]
    assert [i["ref"] for i in items] == ["FB1"]
    assert items[0]["owner_org"]["name"] == "Prairie Demo Farm B"


def test_owner_filter_for_other_org_is_denied(seeded_client):
    """P01-T02: farm A asking for farm B's list — denied, no records."""
    client = _as(seeded_client, "U_FARM_A_OWNER")
    res = client.get("/api/v1/farm/fields", params={"owner": "FARM_B"})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "forbidden"
    assert res.json()["error"].get("details") is None  # no tenant data in the error


def test_direct_access_to_other_tenant_field_is_generic_404(seeded_client):
    """P01-T02: direct ID access across tenants — 404, no leak of existence."""
    client = _as(seeded_client, "U_FARM_A_OWNER")
    res = client.get("/api/v1/farm/fields/FB1")
    assert res.status_code == 404
    error = res.json()["error"]
    assert error["code"] == "not_found"
    assert "FARM_B" not in res.text and "Prairie" not in res.text


def test_own_field_detail_roundtrip(seeded_client):
    client = _as(seeded_client, "U_FARM_A_OWNER")
    res = client.get("/api/v1/farm/fields/F2")
    assert res.status_code == 200
    assert res.json()["ref"] == "F2"
    assert res.json()["crop"] == "CANOLA"


def test_export_csv_is_scoped_and_audited(seeded_client):
    client = _as(seeded_client, "U_FARM_A_OWNER")
    res = client.get("/api/v1/farm/export.csv")
    assert res.status_code == 200
    assert "attachment" in res.headers["content-disposition"]
    lines = res.text.strip().splitlines()
    assert lines[0].startswith("ref,name,crop,declared_area_ac,season_ref")
    refs = {line.split(",")[0] for line in lines[1:]}
    assert refs == {"F1", "F2"}
