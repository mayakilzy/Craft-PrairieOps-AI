"""P03 signals API integration tests (acceptance T01–T06 semantics).

Runs real handlers against the seeded database; the injected clock makes
freshness, staleness and expiry deterministic.
"""

import datetime as dt

import pytest
from conftest import login
from fastapi.testclient import TestClient

from api.app import clock
from api.app.config import Settings
from api.app.db import create_session_factory
from api.app.main import create_app
from api.app.modules.farm.models import DomainEvent
from api.app.modules.signals.models import WeatherSignal


@pytest.fixture()
def owner(seeded_db):
    client = TestClient(create_app(Settings(database_url=seeded_db)))
    login(client, "U_FARM_A_OWNER")
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    yield client
    clock.clear()


def _client(seeded_db, **overrides):
    client = TestClient(create_app(Settings(database_url=seeded_db, **overrides)))
    login(client, "U_FARM_A_OWNER")
    client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
    return client


def _refresh(client):
    res = client.post("/api/v1/signals/refresh", json={})
    assert res.status_code == 200, res.text[:400]
    return res.json()


class TestT01EligibleIneligibleWithReasons:
    def test_fresh_confirmed_ready_rule_allows_eligible_candidate(self, seeded_db, owner):
        assert _refresh(owner)["ok"] is True
        ready = owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        assert ready.status_code == 200, ready.text[:300]
        res = owner.post(
            "/api/v1/signals/windows/evaluate", json={"field_ref": "F1", "slot_minutes": 30}
        )
        assert res.status_code == 200, res.text[:400]
        body = res.json()
        assert body["provenance"] == "FORECAST_CANDIDATE"
        assert body["execution_ready"] is False
        assert body["readiness_status"] == "READY"
        groups = [g for g in body["slots"] if g["result"] == "ELIGIBLE"]
        assert groups, body["slots"]
        assert any("SIGNAL_FRESH" in g["reasons"] for g in groups)
        assert any("READINESS_CONFIRMED" in g["reasons"] for g in groups)

    def test_hard_closure_second_slot_ineligible_with_reason(self, seeded_db, owner):
        _refresh(owner)
        owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        first = owner.post(
            "/api/v1/signals/windows/evaluate", json={"field_ref": "F1", "slot_minutes": 30}
        ).json()
        # The evaluation window is the signal's validity interval; closing
        # its second half makes the second slot INELIGIBLE (grouping may
        # merge both slots into one display group, so compute from the
        # signal window itself).
        window_end = first["signal"]["valid_to"]
        slot_two_start = (
            dt.datetime.fromisoformat(window_end.replace("Z", "+00:00")) - dt.timedelta(minutes=30)
        ).isoformat()
        res = owner.post(
            "/api/v1/signals/windows/evaluate",
            json={
                "field_ref": "F1",
                "slot_minutes": 30,
                "hard_closures": [
                    {"start": slot_two_start, "end": window_end, "cause": "maintenance"}
                ],
            },
        )
        assert res.status_code == 200, res.text[:400]
        slots = res.json()["slots"]
        assert slots[0]["result"] == "ELIGIBLE"
        assert slots[1]["result"] == "INELIGIBLE"
        assert any(r.startswith("HARD_CLOSURE") for r in slots[1]["reasons"])


class TestT02StaleMissingUnknown:
    def test_expired_signal_yields_unknown_with_stale_reason(self, seeded_db, owner):
        _refresh(owner)
        owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        # Advance the injected clock beyond the signal's expiry.
        clock.set_now(clock.utcnow() + dt.timedelta(hours=3))
        res = owner.post(
            "/api/v1/signals/windows/evaluate", json={"field_ref": "F1", "slot_minutes": 30}
        )
        assert res.status_code == 200
        body = res.json()
        assert all(g["result"] == "UNKNOWN" for g in body["slots"])
        assert any("SIGNAL_STALE" in g["reasons"] for g in body["slots"])
        # Time and source are retained, not hidden.
        assert body["signal"]["source"] == "AgentCraft synthetic demo"
        assert body["signal"]["state"] == "STALE"

    def test_unknown_readiness_is_unknown_not_eligible(self, seeded_db, owner):
        _refresh(owner)
        owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "UNKNOWN"})
        res = owner.post(
            "/api/v1/signals/windows/evaluate", json={"field_ref": "F1", "slot_minutes": 30}
        )
        assert res.status_code == 200
        assert all(g["result"] == "UNKNOWN" for g in res.json()["slots"])
        assert any("READINESS_UNKNOWN" in g["reasons"] for g in res.json()["slots"])

    def test_unavailable_mode_no_silent_synthetic_substitution(self, seeded_db):
        client = _client(seeded_db, signals_mode="UNAVAILABLE")
        before = _count_signals(seeded_db)
        clock.clear()
        res = client.post("/api/v1/signals/refresh", json={})
        assert res.status_code == 200
        body = res.json()
        assert body["state"] == "UNAVAILABLE"
        assert body["ok"] is False
        assert "unavailable" in body["error"]
        # No new rows were fabricated and none were re-labeled.
        assert _count_signals(seeded_db) == before
        # Advance the clock so the cached sample is genuinely expired:
        # last valid data stays visible, honestly stale, source retained.
        clock.set_now(clock.utcnow() + dt.timedelta(hours=3))
        current = client.get("/api/v1/signals/current").json()
        assert current["mode"] == "UNAVAILABLE"
        assert current["retrieval_state"] == "UNAVAILABLE"
        items = [i for i in current["items"] if "state" in i]
        assert items
        assert all(i["state"] == "STALE" for i in items)
        assert all(i["source"] == "AgentCraft synthetic demo" for i in items)

    def test_public_mode_missing_never_shows_synthetic(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC", public_adapter_enabled=False)
        res = client.post("/api/v1/signals/refresh", json={})
        assert res.json()["state"] == "ERROR"
        assert "disabled" in res.json()["error"]
        current = client.get("/api/v1/signals/current").json()
        assert current["mode"] == "PUBLIC"
        for item in current["items"]:
            assert item["state"] == "MISSING"
            assert "not substituted" in item["note"]


class TestT03HypotheticalScenario:
    def test_manual_assumption_allowed_not_execution_ready(self, seeded_db, owner):
        res = owner.post(
            "/api/v1/signals/windows/hypothetical",
            json={
                "field_ref": "F1",
                "assumed_precip_probability": 0.10,
                "assumed_readiness": "READY",
            },
        )
        assert res.status_code == 200, res.text[:400]
        body = res.json()
        assert body["provenance"] == "HYPOTHETICAL"
        assert body["execution_ready"] is False
        assert "not execution-ready" in body["note"]
        assert body["assumed_inputs"]["assumed_precip_probability"] == 0.10
        assert "MANUAL_ASSUMPTION" in body["reasons"]


class TestT04BaselineEvaluation:
    def test_fixture_run_computes_expected_numbers(self, seeded_db, owner):
        res = owner.post("/api/v1/signals/evaluation/run", json={"source": "fixture"})
        assert res.status_code == 200, res.text[:400]
        body = res.json()
        assert body["status"] == "COMPLETED"
        assert body["train_rate"] == 0.5
        assert body["brier"] == 0.25
        assert body["train_count"] == 4
        assert body["test_count"] == 2
        assert body["coverage_pct"] == 100.0
        assert body["lineage"]["fixture_sha256"]
        assert "not proven agronomic accuracy" in body["limitations"]
        assert body["version"] == 1

        listed = owner.get("/api/v1/signals/evaluation/runs").json()["items"]
        assert listed[0]["brier"] == 0.25
        assert listed[0]["status"] == "COMPLETED"

    def test_insufficient_data_inline_records(self, seeded_db, owner):
        records = [
            {"event_time": "2027-09-01T14:00:00Z", "issued_at": "2027-09-01T13:00:00Z", "label": 1},
            {"event_time": "2027-09-02T14:00:00Z", "issued_at": "2027-09-02T13:00:00Z", "label": 0},
        ]
        res = owner.post(
            "/api/v1/signals/evaluation/run",
            json={"source": "records", "records": records},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "INSUFFICIENT_DATA"
        assert body["brier"] is None
        assert "needs at least" in body["insufficient_reason"]

    def test_future_leakage_inline_records_rejected(self, seeded_db, owner):
        records = [
            {"event_time": "2027-09-01T14:00:00Z", "issued_at": "2027-09-02T14:00:00Z", "label": 1},
        ] * 6
        res = owner.post(
            "/api/v1/signals/evaluation/run",
            json={"source": "records", "records": records},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "INSUFFICIENT_DATA"
        assert body["valid_records"] == 0
        assert body["coverage_pct"] == 0.0
        assert all("future_leakage" in r["reason"] for r in body["rejected_records"])


class TestT05ReadinessChangeEventAndStaleness:
    def test_readiness_change_marks_prior_windows_stale_and_records_event(self, seeded_db, owner):
        _refresh(owner)
        owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        first = owner.post(
            "/api/v1/signals/windows/evaluate", json={"field_ref": "F1", "slot_minutes": 30}
        ).json()
        eligible = [g for g in first["slots"] if g["result"] == "ELIGIBLE"]
        assert eligible

        change = owner.post(
            "/api/v1/signals/readiness", json={"field_ref": "F1", "status": "NOT_READY"}
        )
        assert change.status_code == 200
        assert change.json()["windows_marked_stale"] >= len(eligible)

        windows = owner.get("/api/v1/signals/windows?field_ref=F1").json()["items"]
        stale = [w for w in windows if w["stale"]]
        assert stale
        assert all(w["stale_reason"] == "readiness_changed" for w in stale)
        # Prior results remain traceable: the ELIGIBLE rows still exist.
        assert any(w["result"] == "ELIGIBLE" for w in stale)
        assert all(w["state_version"] >= 2 for w in stale)

        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            events = list(
                session.scalars(
                    DomainEvent.__table__.select().where(
                        DomainEvent.event_type == "farm.readiness.updated"
                    )
                )
            )
        assert events, "readiness change event recorded for P04"

    def test_new_evaluation_after_change_uses_new_readiness(self, seeded_db, owner):
        _refresh(owner)
        owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "NOT_READY"})
        res = owner.post(
            "/api/v1/signals/windows/evaluate", json={"field_ref": "F1", "slot_minutes": 30}
        )
        assert res.status_code == 200
        assert all(g["result"] == "INELIGIBLE" for g in res.json()["slots"])
        assert any("CROP_NOT_READY" in g["reasons"] for g in res.json()["slots"])


class TestT06PublicDisabledAndOrgIsolation:
    def test_public_manual_ingest_with_provenance(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        ingest = client.post(
            "/api/v1/signals/public/ingest",
            json={
                "source_name": "ECCC manual download",
                "license": "Open Government Licence – Canada",
                "records": [
                    {
                        "variable": "precip_probability",
                        "value": 0.25,
                        "unit": "fraction",
                        "issued_at": "2027-09-15T12:00:00Z",
                        "valid_from": "2027-09-15T14:00:00Z",
                        "valid_to": "2027-09-15T15:00:00Z",
                    }
                ],
            },
        )
        assert ingest.status_code == 200, ingest.text[:400]
        assert ingest.json()["inserted"] == 1
        current = client.get("/api/v1/signals/current").json()
        items = {i["variable"]: i for i in current["items"] if "value" in i}
        assert items["precip_probability"]["value"] == 0.25
        assert items["precip_probability"]["origin"] == "PUBLIC"
        assert "Open Government Licence" in items["precip_probability"]["source"]

    def test_farm_b_cannot_read_farm_a_observations(self, seeded_db, owner):
        """Authorized access only: farm B sees neither A's readiness nor
        A's windows; the demo stays useful offline with B's own signals."""
        _refresh(owner)  # farm A refresh
        b_client = TestClient(create_app(Settings(database_url=seeded_db)))
        login(b_client, "U_FARM_B_OWNER")
        b_client.headers.update({"X-CSRF-Token": b_client.cookies.get("prairieops_csrf")})

        readiness = b_client.get("/api/v1/signals/readiness?field_ref=F1")
        assert readiness.status_code == 404
        windows = b_client.get("/api/v1/signals/windows?field_ref=F1")
        assert windows.status_code == 404
        b_windows = b_client.get("/api/v1/signals/windows").json()["items"]
        assert all(w["field_ref"] != "F1" for w in b_windows)

        # Farm B's own demo still works offline (its seeded synthetic signal).
        b_current = b_client.get("/api/v1/signals/current").json()
        assert b_current["mode"] == "SYNTHETIC"
        assert any(i.get("state") in ("FRESH", "STALE") for i in b_current["items"])

    def test_operator_cannot_manage_signals(self, seeded_db, owner):
        op = TestClient(create_app(Settings(database_url=seeded_db)))
        login(op, "U_FARM_A_OPERATOR")
        op.headers.update({"X-CSRF-Token": op.cookies.get("prairieops_csrf")})
        res = op.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        assert res.status_code == 403
        reading = op.get("/api/v1/signals/current")
        assert reading.status_code == 200


class TestRules:
    def test_rule_versioning_and_conflict(self, seeded_db, owner):
        create = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_DEMO_V2",
                "version": 1,
                "conditions": {"max_precip_probability": 0.25},
            },
        )
        assert create.status_code == 200
        conflict = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_DEMO_V2",
                "version": 1,
                "conditions": {"max_precip_probability": 0.30},
            },
        )
        assert conflict.status_code == 409
        bumped = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_DEMO_V2",
                "version": 2,
                "conditions": {"max_precip_probability": 0.30},
            },
        )
        assert bumped.status_code == 200
        assert bumped.json()["version"] == 2

    def test_rule_precip_probability_must_be_fraction(self, seeded_db, owner):
        res = owner.post(
            "/api/v1/signals/rules",
            json={"rule_id": "R_BAD", "conditions": {"max_precip_probability": 1.5}},
        )
        assert res.status_code == 422


class TestStatusAndRefresh:
    def test_status_reports_mode_state_and_cache(self, seeded_db, owner):
        _refresh(owner)
        status = owner.get("/api/v1/signals/status").json()
        assert status["mode"] == "SYNTHETIC"
        assert status["state"] == "OK"
        assert status["cached_signal"]["variable"] in ("precip_probability", "air_temperature")
        assert status["last_success_at"] is not None

    def test_refresh_emits_forecast_event(self, seeded_db, owner):
        _refresh(owner)
        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            events = list(
                session.scalars(
                    DomainEvent.__table__.select().where(
                        DomainEvent.event_type == "signal.forecast.updated"
                    )
                )
            )
        assert events

    def test_history_lists_both_variables(self, seeded_db, owner):
        _refresh(owner)
        items = owner.get("/api/v1/signals/history").json()["items"]
        variables = {i["variable"] for i in items}
        assert "precip_probability" in variables
        assert "air_temperature" in variables


def _count_signals(seeded_db) -> int:
    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        return len(list(session.scalars(WeatherSignal.__table__.select())))
