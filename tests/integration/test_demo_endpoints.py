"""Integration tests for demo personas, demo status, clock and the guarded reset.

P00-T06/P01-T06: demo routes (personas, clock, reset) are confined to the
isolated demo environment; outside it they answer 403 demo_disabled.
"""

from conftest import login, make_client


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


def _count_fields(database_url: str) -> int:
    from api.app.db import create_session_factory
    from api.app.modules.farm.models import Field

    factory = create_session_factory(database_url=database_url)
    with factory() as session:
        return len(list(session.query(Field)))


def test_reset_works_in_demo_mode(seeded_client):
    """Reset re-seeds the isolated demo database in place and clears sessions."""
    login(seeded_client, "U_FARM_A_OWNER")
    res = seeded_client.post("/api/v1/demo/reset")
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


def test_reset_refused_when_demo_mode_disabled(seeded_db):
    """P00-T06: reset is refused outside the demo environment, data untouched."""
    client = make_client(seeded_db, demo_mode=False)
    res = client.post("/api/v1/demo/reset")
    assert res.status_code == 403
    error = res.json()["error"]
    assert error["code"] == "demo_disabled"
    assert _count_fields(seeded_db) == 3


def test_reset_refused_when_database_not_demo_seeded(migrated_db):
    """P00-T06: reset is refused on a database without the demo seed marker."""
    client = make_client(migrated_db)
    res = client.post("/api/v1/demo/reset")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "not_demo_database"


def test_demo_clock_injection_and_expiry_visibility(seeded_client):
    """P01-T04 helper: the demo clock can be set, read and cleared."""
    res = seeded_client.post("/api/v1/demo/clock", json={"now": "2030-06-01T12:00:00+00:00"})
    assert res.status_code == 200
    body = res.json()
    assert body["injected"] is True
    assert body["clock_now"].startswith("2030-06-01")

    res = seeded_client.get("/api/v1/demo/clock")
    assert res.status_code == 200
    assert res.json()["injected"] is True

    res = seeded_client.delete("/api/v1/demo/clock")
    assert res.status_code == 200
    assert res.json()["injected"] is False
    assert not res.json()["clock_now"].startswith("2030-")


def test_demo_clock_disabled_outside_demo_mode(seeded_db):
    client = make_client(seeded_db, demo_mode=False)
    res = client.post("/api/v1/demo/clock", json={"now": "2030-06-01T12:00:00+00:00"})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "demo_disabled"


def test_demo_clock_rejects_naive_datetime(seeded_client):
    res = seeded_client.post("/api/v1/demo/clock", json={"now": "2030-06-01T12:00:00"})
    assert res.status_code == 422
    seeded_client.delete("/api/v1/demo/clock")
