"""Integration tests for demo personas, demo status and the guarded reset (P00-T06)."""

from conftest import make_client


def test_personas_list_is_synthetic_and_explicit(seeded_client):
    res = seeded_client.get("/api/v1/demo/personas")
    assert res.status_code == 200
    body = res.json()
    assert len(body["items"]) == 12
    assert body["meta"]["origin"] == "SYNTHETIC"
    assert "P01" in body["meta"]["notice"]

    owner = next(p for p in body["items"] if p["ref"] == "U_FARM_A_OWNER")
    assert owner["display_name"].startswith("Prairie Demo Farm A")
    assert owner["memberships"][0]["role"] == "FARM_OWNER"
    assert owner["memberships"][0]["org_type"] == "FARM"


def test_demo_status_reports_seed(seeded_client):
    res = seeded_client.get("/api/v1/demo/status")
    assert res.status_code == 200
    body = res.json()
    assert body["demo_mode"] is True
    assert body["seed"]["demo"] is True
    assert body["seed"]["counts"]["organizations"] == 6


def test_reset_works_in_demo_mode(seeded_client, seeded_db):
    """Reset re-seeds the isolated demo database in place."""
    res = seeded_client.post("/api/v1/demo/reset")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "reset"
    assert body["result"]["counts"]["fields"] == 3

    # The data is back, fresh and complete:
    fields = seeded_client.get("/api/v1/farm/fields").json()
    assert fields["meta"]["count"] == 3


def test_reset_refused_when_demo_mode_disabled(seeded_db):
    """P00-T06: reset is refused outside the demo environment."""
    client = make_client(seeded_db, demo_mode=False)
    res = client.post("/api/v1/demo/reset")
    assert res.status_code == 403
    error = res.json()["error"]
    assert error["code"] == "demo_disabled"
    # Data untouched:
    assert len(client.get("/api/v1/farm/fields").json()["items"]) == 3


def test_reset_refused_when_database_not_demo_seeded(migrated_db):
    """P00-T06: reset is refused on a database without the demo seed marker."""
    client = make_client(migrated_db)
    res = client.post("/api/v1/demo/reset")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "not_demo_database"
