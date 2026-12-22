"""Integration tests for the seeded farm records endpoint (P00-T03 read path)."""


def test_list_fields_after_seed(seeded_client):
    res = seeded_client.get("/api/v1/farm/fields")
    assert res.status_code == 200
    body = res.json()
    assert body["meta"]["count"] == 3
    assert body["meta"]["origin"] == "SYNTHETIC"
    assert body["meta"]["source"] == "master-plan/fixtures/seed_scenario.json"

    by_ref = {f["ref"]: f for f in body["items"]}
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


def test_list_fields_owner_filter(seeded_client):
    res = seeded_client.get("/api/v1/farm/fields", params={"owner": "FARM_B"})
    assert res.status_code == 200
    items = res.json()["items"]
    assert len(items) == 1
    assert items[0]["ref"] == "FB1"
    assert items[0]["owner_org"]["name"] == "Prairie Demo Farm B"


def test_list_fields_unknown_owner_is_404(seeded_client):
    res = seeded_client.get("/api/v1/farm/fields", params={"owner": "NOPE"})
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "not_found"


def test_list_fields_empty_when_unseeded(client):
    """Unseeded but migrated database -> honest empty state, not an error."""
    res = client.get("/api/v1/farm/fields")
    assert res.status_code == 200
    body = res.json()
    assert body["items"] == []
    assert body["meta"]["count"] == 0
