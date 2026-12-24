"""P03 signals API integration tests (acceptance T01–T06 semantics).

Runs real handlers against the seeded database; the injected clock makes
freshness, staleness and expiry deterministic.
"""

import datetime as dt

import pytest
from conftest import login
from fastapi.testclient import TestClient
from sqlalchemy import select as _sa_select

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


# ----------------------------------------------------------- review-01 ----
# Regression tests for the P03 review-01 corrective tasks. Each test hits
# the corrected boundary or bypass directly through the real API.


def _domain_events(seeded_db, event_type):
    """ORM rows (not core-table scalars) so payload/origin are accessible."""
    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        return list(
            session.scalars(_sa_select(DomainEvent).where(DomainEvent.event_type == event_type))
        )


def _latest_windows(client, field_ref=None):
    path = "/api/v1/signals/windows" + (f"?field_ref={field_ref}" if field_ref else "")
    res = client.get(path)
    assert res.status_code == 200, res.text[:400]
    return res.json()["items"]


def _evaluate(client, **payload):
    res = client.post("/api/v1/signals/windows/evaluate", json=payload)
    assert res.status_code == 200, res.text[:400]
    return res.json()


class TestReview01Task1WindowValidation:
    """Malformed/large windows → structured 422; final slot clipped;
    rule crop/operation scope enforced; freshness bypass closed."""

    def test_unreasonably_large_window_rejected_with_structured_error(self, seeded_db, owner):
        _refresh(owner)
        sig = _evaluate(owner, field_ref="F1", slot_minutes=30)["signal"]
        res = owner.post(
            "/api/v1/signals/windows/evaluate",
            json={
                "field_ref": "F1",
                "slot_minutes": 15,
                "window_start": sig["valid_from"],
                "window_end": "2027-01-01T00:00:00Z",
            },
        )
        assert res.status_code == 422
        error = res.json()["error"]
        assert error["code"] == "window_invalid"
        assert "documented limit" in error["message"]

    def test_final_slot_clipped_to_requested_window_end(self, seeded_db, owner):
        _refresh(owner)
        sig = _evaluate(owner, field_ref="F1", slot_minutes=30)["signal"]
        window_end = sig["valid_to"].replace("Z", "+00:00")
        from datetime import datetime as _dt

        end = _dt.fromisoformat(window_end) + dt.timedelta(minutes=15)
        _evaluate(
            owner,
            field_ref="F1",
            slot_minutes=30,
            window_start=sig["valid_from"],
            window_end=end.isoformat(),
        )
        rows = [w for w in _latest_windows(owner, "F1") if not w["stale"]]
        assert rows
        max_end = max(w["slot_end_at"] for w in rows)
        assert max_end <= end.isoformat(), "no slot may extend past the requested end"
        # The final slot is clipped, not rounded up to a full 30 minutes.
        assert max_end == end.isoformat()

    def test_rule_crop_scope_enforced(self, seeded_db, owner):
        create = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_WHEAT_ONLY",
                "version": 1,
                "crop_codes": ["WHEAT"],
                "conditions": {"max_precip_probability": 0.3},
            },
        )
        assert create.status_code == 200, create.text[:300]
        # F2 grows CANOLA — a WHEAT-only rule must not evaluate it.
        res = owner.post(
            "/api/v1/signals/windows/evaluate",
            json={"field_ref": "F2", "rule_id": "R_WHEAT_ONLY", "slot_minutes": 30},
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "rule_not_applicable"
        assert "CANOLA" in res.json()["error"]["message"]

    def test_rule_operation_scope_enforced(self, seeded_db, owner):
        _refresh(owner)
        res = owner.post(
            "/api/v1/signals/windows/evaluate",
            json={"field_ref": "F1", "operation": "SWATHING", "slot_minutes": 30},
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "rule_not_applicable"

    def test_stale_signal_with_freshness_disabled_never_eligible(self, seeded_db, owner):
        """The Task 1 bypass: a rule that disables freshness checking must
        not turn stale/missing required signals into ELIGIBLE slots."""
        create = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_NO_FRESHNESS",
                "version": 1,
                "conditions": {"max_precip_probability": 0.3, "freshness_required": False},
            },
        )
        assert create.status_code == 200, create.text[:300]
        # Advance the clock past every stored signal's expiry.
        clock.set_now(clock.utcnow() + dt.timedelta(hours=6))
        body = _evaluate(owner, field_ref="F1", rule_id="R_NO_FRESHNESS", slot_minutes=30)
        assert body["readiness_status"] == "UNKNOWN"
        eligible = [g for g in body["slots"] if g["result"] == "ELIGIBLE"]
        assert not eligible, "stale required signals must never yield ELIGIBLE"
        assert any("SIGNAL_STALE" in g["reasons"] for g in body["slots"])

    def test_missing_signal_with_freshness_disabled_never_eligible(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC", public_adapter_enabled=False)
        create = client.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_NO_FRESHNESS",
                "version": 1,
                "conditions": {"max_precip_probability": 0.3, "freshness_required": False},
            },
        )
        assert create.status_code == 200, create.text[:300]
        body = _evaluate(client, field_ref="F1", rule_id="R_NO_FRESHNESS", slot_minutes=30)
        eligible = [g for g in body["slots"] if g["result"] == "ELIGIBLE"]
        assert not eligible, "missing required signals must never yield ELIGIBLE"
        assert all(g["result"] == "UNKNOWN" for g in body["slots"])


class TestReview01Task2Confirmation:
    """Confirmation is authoritative and traceable: specific assessment id
    + expected version, revalidation against current inputs, attribution,
    and structured rejections for every bypass."""

    def _eligible_candidate(self, client):
        _refresh(client)
        ready = client.post(
            "/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"}
        )
        assert ready.status_code == 200, ready.text[:300]
        _evaluate(client, field_ref="F1", slot_minutes=30)
        rows = [
            w
            for w in _latest_windows(client, "F1")
            if w["provenance"] == "FORECAST_CANDIDATE"
            and w["result"] == "ELIGIBLE"
            and not w["stale"]
            and not w["expired"]
        ]
        assert rows
        return rows[0]

    def _confirm(self, client, assessment, **overrides):
        payload = {
            "assessment_id": assessment["id"],
            "expected_state_version": assessment["state_version"],
        }
        payload.update(overrides)
        return client.post("/api/v1/signals/windows/confirm", json=payload)

    def test_confirmation_success_flow_is_revalidated_and_traceable(self, seeded_db, owner):
        candidate = self._eligible_candidate(owner)
        res = self._confirm(owner, candidate)
        assert res.status_code == 200, res.text[:500]
        body = res.json()
        assert body["provenance"] == "USER_CONFIRMED"
        assert body["execution_ready"] is True
        assert body["result"] == "ELIGIBLE"
        assert body["confirmed_from_assessment_id"] == candidate["id"]
        assert body["confirmed_by"] == "U_FARM_A_OWNER"
        assert body["confirmed_at"] is not None
        assert "USER_CONFIRMED_WINDOW" in body["reasons"]
        assert body["rule_id"] == candidate["rule_id"]
        assert body["rule_version"] == candidate["rule_version"]
        assert body["slot_start_at"] == candidate["slot_start_at"]

        # The source candidate is superseded: stale, preserved, versioned.
        superseded = [w for w in _latest_windows(owner, "F1") if w["id"] == candidate["id"]]
        assert superseded and superseded[0]["stale"]
        assert superseded[0]["stale_reason"] == "window_confirmed"

        # Event carries the confirmed window id and attribution.
        events = _domain_events(seeded_db, "signal.window.confirmed")
        assert events
        import json as _json

        payload = _json.loads(events[-1].payload_json)
        assert payload["confirmed_by"] == "U_FARM_A_OWNER"
        assert payload["confirmed_from_assessment_id"] == candidate["id"]
        assert payload["revalidated"] is True

    def test_double_confirmation_rejected(self, seeded_db, owner):
        candidate = self._eligible_candidate(owner)
        first = self._confirm(owner, candidate)
        assert first.status_code == 200
        second = self._confirm(owner, candidate)
        assert second.status_code == 422
        assert second.json()["error"]["code"] == "confirmation_rejected"

    def test_unknown_assessment_id_rejected(self, seeded_db, owner):
        res = owner.post(
            "/api/v1/signals/windows/confirm",
            json={"assessment_id": "does-not-exist", "expected_state_version": 1},
        )
        assert res.status_code == 404

    def test_wrong_expected_version_rejected(self, seeded_db, owner):
        candidate = self._eligible_candidate(owner)
        res = self._confirm(owner, candidate, expected_state_version=candidate["state_version"] + 5)
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "window_version_conflict"

    def test_hypothetical_cannot_be_confirmed(self, seeded_db, owner):
        _refresh(owner)
        hypo = owner.post(
            "/api/v1/signals/windows/hypothetical",
            json={
                "field_ref": "F1",
                "assumed_precip_probability": 0.10,
                "assumed_readiness": "READY",
                "start_at": (clock.utcnow() + dt.timedelta(hours=1)).isoformat(),
                "end_at": (clock.utcnow() + dt.timedelta(hours=2)).isoformat(),
            },
        )
        assert hypo.status_code == 200, hypo.text[:300]
        row = hypo.json()
        res = self._confirm(owner, row)
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "confirmation_rejected"

    def test_hard_closed_period_cannot_be_confirmed_eligible(self, seeded_db, owner):
        """An explicitly blocked period must never become an eligible
        window through confirmation alone (Task 2)."""
        _refresh(owner)
        ready = owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        assert ready.status_code == 200
        sig = _evaluate(owner, field_ref="F1", slot_minutes=30)["signal"]
        blocked = owner.post(
            "/api/v1/signals/windows/evaluate",
            json={
                "field_ref": "F1",
                "slot_minutes": 30,
                "hard_closures": [
                    {"start": sig["valid_from"], "end": sig["valid_to"], "cause": "maintenance"}
                ],
            },
        )
        assert blocked.status_code == 200
        assert all(g["result"] != "ELIGIBLE" for g in blocked.json()["slots"])
        rows = [
            w
            for w in _latest_windows(owner, "F1")
            if w["provenance"] == "FORECAST_CANDIDATE" and w["result"] == "INELIGIBLE"
        ]
        assert rows
        res = self._confirm(owner, rows[0])
        assert res.status_code == 422
        error = res.json()["error"]
        assert error["code"] == "confirmation_rejected"

    def test_stale_assessment_cannot_be_confirmed(self, seeded_db, owner):
        candidate = self._eligible_candidate(owner)
        change = owner.post(
            "/api/v1/signals/readiness", json={"field_ref": "F1", "status": "NOT_READY"}
        )
        assert change.status_code == 200
        res = self._confirm(owner, candidate)
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "confirmation_rejected"
        assert "stale" in res.json()["error"]["message"]

    def test_expired_window_cannot_be_confirmed(self, seeded_db, owner):
        candidate = self._eligible_candidate(owner)
        clock.set_now(clock.utcnow() + dt.timedelta(hours=5))
        res = self._confirm(owner, candidate)
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "confirmation_rejected"
        assert "past" in res.json()["error"]["message"].lower()

    def test_stale_confirmed_window_never_execution_ready_at_read(self, seeded_db, owner):
        candidate = self._eligible_candidate(owner)
        confirmed = self._confirm(owner, candidate)
        assert confirmed.status_code == 200
        assert confirmed.json()["execution_ready"] is True
        # A readiness change invalidates the confirmed window too.
        change = owner.post(
            "/api/v1/signals/readiness", json={"field_ref": "F1", "status": "NOT_READY"}
        )
        assert change.status_code == 200
        rows = [w for w in _latest_windows(owner, "F1") if w["id"] == confirmed.json()["id"]]
        assert rows and rows[0]["stale"]
        assert rows[0]["execution_ready"] is False

    def test_expired_confirmed_window_never_execution_ready_at_read(self, seeded_db, owner):
        candidate = self._eligible_candidate(owner)
        confirmed = self._confirm(owner, candidate)
        assert confirmed.status_code == 200
        clock.set_now(clock.utcnow() + dt.timedelta(hours=5))
        rows = [w for w in _latest_windows(owner, "F1") if w["id"] == confirmed.json()["id"]]
        assert rows
        assert rows[0]["expired"] is True
        assert rows[0]["execution_ready"] is False


class TestReview01Task3UnifiedReadiness:
    """Both readiness write paths share one lifecycle; refresh, ingest and
    rule changes invalidate affected assessments; events carry meaningful
    resource ids and honest origins."""

    def _events(self, seeded_db, event_type):
        return _domain_events(seeded_db, event_type)

    def test_farm_readiness_path_shares_the_lifecycle(self, seeded_db, owner):
        _refresh(owner)
        ready = owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        assert ready.status_code == 200
        _evaluate(owner, field_ref="F1", slot_minutes=30)
        before = len(self._events(seeded_db, "farm.readiness.updated"))

        # The P02 endpoint (farm/fields/{id}/readiness) — same lifecycle.
        res = owner.post("/api/v1/farm/fields/F1/readiness", json={"status": "NOT_READY"})
        assert res.status_code == 200, res.text[:400]

        # Prior windows were invalidated by the P02 path as well.
        rows = [w for w in _latest_windows(owner, "F1") if w["provenance"] == "FORECAST_CANDIDATE"]
        assert rows and all(w["stale"] for w in rows)
        assert all(w["stale_reason"] == "readiness_changed" for w in rows)

        events = self._events(seeded_db, "farm.readiness.updated")
        assert len(events) == before + 1
        event = events[-1]
        import json as _json

        payload = _json.loads(event.payload_json)
        # Meaningful resource identity: the readiness record id and its
        # observation sequence — not a stale-window count.
        assert event.resource_type == "crop_readiness"
        assert event.resource_ref.startswith("read-")
        assert event.resource_version >= 2  # second observation for F1
        assert payload["field_ref"] == "F1"
        assert payload["source_endpoint"] == "farm"
        assert payload["stale_windows"] >= 1

    def test_signals_readiness_path_emits_same_event_shape(self, seeded_db, owner):
        res = owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        assert res.status_code == 200
        body = res.json()
        assert body["readiness_record_id"].startswith("read-")
        assert body["readiness_sequence"] >= 1
        events = self._events(seeded_db, "farm.readiness.updated")
        assert events
        event = events[-1]
        assert event.resource_type == "crop_readiness"
        assert event.resource_ref == body["readiness_record_id"]
        assert event.resource_version == body["readiness_sequence"]

    def test_refresh_invalidates_signal_based_windows_only(self, seeded_db, owner):
        _refresh(owner)
        owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        _evaluate(owner, field_ref="F1", slot_minutes=30)
        hypo = owner.post(
            "/api/v1/signals/windows/hypothetical",
            json={
                "field_ref": "F1",
                "assumed_precip_probability": 0.10,
                "assumed_readiness": "READY",
                "start_at": (clock.utcnow() + dt.timedelta(hours=3)).isoformat(),
                "end_at": (clock.utcnow() + dt.timedelta(hours=4)).isoformat(),
            },
        )
        assert hypo.status_code == 200
        hypo_id = hypo.json()["id"]

        refresh = _refresh(owner)
        assert refresh["invalidated_windows"] >= 1
        rows = _latest_windows(owner, "F1")
        candidates = [w for w in rows if w["provenance"] == "FORECAST_CANDIDATE"]
        assert candidates and all(w["stale"] for w in candidates)
        assert all(w["stale_reason"] == "signals_updated" for w in candidates)
        # Hypothetical scenarios rest on manual assumptions: untouched.
        hypo_rows = [w for w in rows if w["id"] == hypo_id]
        assert hypo_rows and not hypo_rows[0]["stale"]

    def test_public_ingest_invalidates_windows_in_public_mode(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        client.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        _evaluate(client, field_ref="F1", slot_minutes=30)
        now = clock.utcnow()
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
                        "issued_at": (now - dt.timedelta(hours=2)).isoformat(),
                        "valid_from": (now - dt.timedelta(hours=1)).isoformat(),
                        "valid_to": now.isoformat(),
                    }
                ],
            },
        )
        assert ingest.status_code == 200, ingest.text[:400]
        assert ingest.json()["invalidated_windows"] >= 1
        rows = [w for w in _latest_windows(client, "F1") if w["provenance"] == "FORECAST_CANDIDATE"]
        assert rows and all(w["stale"] for w in rows)
        assert all(w["stale_reason"] == "signals_updated" for w in rows)

    def test_new_rule_version_invalidates_windows_of_that_rule(self, seeded_db, owner):
        _refresh(owner)
        owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        _evaluate(owner, field_ref="F1", slot_minutes=30)
        create = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "DEMO_R1",
                "version": 2,
                "conditions": {"max_precip_probability": 0.25},
            },
        )
        assert create.status_code == 200, create.text[:300]
        assert create.json()["invalidated_windows"] >= 1
        rows = [w for w in _latest_windows(owner, "F1") if w["rule_id"] == "DEMO_R1"]
        assert rows and all(w["stale"] for w in rows)
        assert all(w["stale_reason"] == "rule_updated" for w in rows)


class TestReview01Task4PublicIngest:
    """Probability units normalized before persistence; invalid values and
    temporal relationships rejected; public data is real, honest and never
    silently disposable; modes are consistent."""

    def _ingest(self, client, record, **extra):
        payload = {
            "source_name": "ECCC manual download",
            "license": "Open Government Licence – Canada",
            "records": [record],
        }
        payload.update(extra)
        return client.post("/api/v1/signals/public/ingest", json=payload)

    def _record(self, **overrides):
        now = clock.utcnow()
        base = {
            "variable": "precip_probability",
            "value": 0.25,
            "unit": "fraction",
            "issued_at": (now - dt.timedelta(hours=2)).isoformat(),
            "valid_from": (now - dt.timedelta(hours=1)).isoformat(),
            "valid_to": (now + dt.timedelta(hours=1)).isoformat(),
        }
        base.update(overrides)
        return base

    def test_percent_unit_converted_to_normalized_fraction(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        res = self._ingest(client, self._record(value=25.0, unit="percent"))
        assert res.status_code == 200, res.text[:400]
        item = res.json()["items"][0]
        assert item["value"] == 0.25
        assert item["unit"] == "fraction"

    def test_incompatible_precip_unit_rejected(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        res = self._ingest(client, self._record(unit="mm"))
        assert res.status_code == 422
        assert "fraction" in res.json()["error"]["message"]

    def test_fraction_out_of_range_rejected(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        res = self._ingest(client, self._record(value=1.5, unit="fraction"))
        assert res.status_code == 422

    def test_percent_out_of_range_rejected(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        res = self._ingest(client, self._record(value=150.0, unit="percent"))
        assert res.status_code == 422

    def test_expires_before_valid_to_rejected(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        now = clock.utcnow()
        res = self._ingest(
            client,
            self._record(expires_at=(now - dt.timedelta(hours=2)).isoformat()),
        )
        assert res.status_code == 422
        assert "expires_at" in res.json()["error"]["message"]

    def test_unknown_quality_rejected(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        res = self._ingest(client, self._record(quality="GARBAGE"))
        assert res.status_code == 422

    def test_future_issued_signal_is_not_current_evidence(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        res = self._ingest(
            client,
            self._record(
                issued_at="2027-09-15T12:00:00Z",
                valid_from="2027-09-15T14:00:00Z",
                valid_to="2027-09-15T15:00:00Z",
            ),
        )
        assert res.status_code == 200, res.text[:400]
        current = client.get("/api/v1/signals/current").json()
        precip = [i for i in current["items"] if i.get("variable") == "precip_probability"]
        assert precip and precip[0]["state"] == "STALE"

    def test_suspect_quality_excluded_from_decisions(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        res = self._ingest(client, self._record(value=0.25, quality="SUSPECT"))
        assert res.status_code == 200, res.text[:400]
        client.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        body = _evaluate(client, field_ref="F1", slot_minutes=30)
        # The only available public signal is SUSPECT — decisions never
        # consume it, so the evaluation honestly reports a missing signal.
        assert not [g for g in body["slots"] if g["result"] == "ELIGIBLE"]

    def test_ingested_public_rows_are_not_demo_disposable(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        res = self._ingest(client, self._record())
        assert res.status_code == 200
        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            rows = list(
                session.scalars(_sa_select(WeatherSignal).where(WeatherSignal.origin == "PUBLIC"))
            )
        assert rows
        assert all(not row.demo for row in rows)

    def test_ingest_event_is_public_not_synthetic(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        res = self._ingest(client, self._record())
        assert res.status_code == 200
        events = _domain_events(seeded_db, "signal.forecast.updated")
        ingest_events = [e for e in events if e.origin == "PUBLIC"]
        assert ingest_events
        assert all(not e.demo for e in ingest_events)

    def test_status_and_current_agree_on_the_configured_mode(self, seeded_db):
        # The seeded source state row says SYNTHETIC; the CONFIGURED mode
        # is authoritative everywhere (Task 4 consistency).
        client = _client(seeded_db, signals_mode="UNAVAILABLE")
        status = client.get("/api/v1/signals/status").json()
        current = client.get("/api/v1/signals/current").json()
        assert status["mode"] == "UNAVAILABLE"
        assert current["mode"] == "UNAVAILABLE"


class TestReview01Task5EvaluationPartitions:
    """Invalid partitions are structured INSUFFICIENT_DATA results, never
    HTTP 500s; lineage covers inline datasets too."""

    def _run(self, client, records, train_count=None, test_count=None):
        payload = {"source": "records", "records": records}
        if train_count is not None:
            payload["train_count"] = train_count
        if test_count is not None:
            payload["test_count"] = test_count
        return client.post("/api/v1/signals/evaluation/run", json=payload)

    @staticmethod
    def _records(n: int) -> list[dict]:
        return [
            {
                "event_time": f"2027-09-{d:02d}T14:00:00Z",
                "issued_at": f"2027-09-{d:02d}T13:00:00Z",
                "label": d % 2,
            }
            for d in range(1, n + 1)
        ]

    def test_partition_exceeding_dataset_is_structured_not_500(self, seeded_db, owner):
        res = self._run(owner, self._records(6), train_count=4, test_count=3)
        assert res.status_code == 200, res.text[:400]
        body = res.json()
        assert body["status"] == "INSUFFICIENT_DATA"
        assert body["invalid_split"] is True
        assert "exceed" in body["insufficient_reason"]
        assert body["train_rate"] is None and body["brier"] is None

    def test_equal_time_straddle_is_structured_not_500(self, seeded_db, owner):
        records = self._records(4)  # Sept 1–4
        records.append(
            {  # duplicate of Sept 4 — a 4/2 split would straddle it
                "event_time": "2027-09-04T14:00:00Z",
                "issued_at": "2027-09-04T13:00:00Z",
                "label": 1,
            }
        )
        records.append(
            {
                "event_time": "2027-09-05T14:00:00Z",
                "issued_at": "2027-09-05T13:00:00Z",
                "label": 0,
            }
        )
        res = self._run(owner, records, train_count=4, test_count=2)
        assert res.status_code == 200, res.text[:400]
        body = res.json()
        assert body["status"] == "INSUFFICIENT_DATA"
        assert body["invalid_split"] is True
        assert "straddle" in body["insufficient_reason"]

    def test_inline_lineage_carries_records_hash_and_model(self, seeded_db, owner):
        res = self._run(owner, self._records(6), train_count=4, test_count=2)
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "COMPLETED"
        assert body["lineage"]["records_sha256"]
        assert len(body["lineage"]["records_sha256"]) == 64
        assert body["model"] == {"kind": "constant_empirical_rate", "version": 1}
        assert body["split"]["train_until"] < body["split"]["holdout_from"]


# ----------------------------------------------------------- review-02 ----
# Regression tests for the P03 review-02 corrective tasks: rule version
# lifecycle, atomic confirmation + legacy safety, mode-aware operational
# evidence, and the issued-at training cutoff.


class TestReview02Task1RuleLifecycle:
    """Superseded rule versions never grant new operational eligibility;
    versions are created sequentially; history stays readable."""

    def test_superseded_version_cannot_evaluate_or_confirm(self, seeded_db, owner):
        _refresh(owner)
        owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        # v1 with limit 0.30: precip 0.20 evaluates ELIGIBLE.
        v1 = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_LIMIT",
                "version": 1,
                "conditions": {"max_precip_probability": 0.30},
            },
        )
        assert v1.status_code == 200, v1.text[:300]
        first = _evaluate(owner, field_ref="F1", rule_id="R_LIMIT", slot_minutes=30)
        assert [g for g in first["slots"] if g["result"] == "ELIGIBLE"]

        # v2 with limit 0.10: same signal (0.20) is now above the limit.
        v2 = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_LIMIT",
                "version": 2,
                "conditions": {"max_precip_probability": 0.10},
            },
        )
        assert v2.status_code == 200, v2.text[:300]
        assert v2.json()["superseded_versions"] == 1

        # Default evaluation now uses v2 and rejects the conditions.
        second = _evaluate(owner, field_ref="F1", rule_id="R_LIMIT", slot_minutes=30)
        assert second["rule"]["version"] == 2
        assert all(g["result"] == "INELIGIBLE" for g in second["slots"])
        assert any("PRECIP_ABOVE_LIMIT" in g["reasons"] for g in second["slots"])

        # Explicitly requesting superseded v1 → structured rejection.
        stale_req = owner.post(
            "/api/v1/signals/windows/evaluate",
            json={
                "field_ref": "F1",
                "rule_id": "R_LIMIT",
                "rule_version": 1,
                "slot_minutes": 30,
            },
        )
        assert stale_req.status_code == 422
        error = stale_req.json()["error"]
        assert error["code"] == "rule_not_active"
        assert error["details"]["active_version"] == 2

        # v1 remains in historical records, deactivated; v2 active.
        rules = owner.get("/api/v1/signals/rules").json()["items"]
        by_version = {r["version"]: r for r in rules if r["rule_id"] == "R_LIMIT"}
        assert by_version[1]["active"] is False
        assert by_version[2]["active"] is True

        # No confirmable operational window exists under v1: the only
        # ELIGIBLE candidates were invalidated when v2 superseded v1.
        confirmable = [
            w
            for w in _latest_windows(owner, "F1")
            if w["rule_id"] == "R_LIMIT" and w["result"] == "ELIGIBLE" and not w["stale"]
        ]
        assert not confirmable

    def test_out_of_order_version_creation_rejected(self, seeded_db, owner):
        create_v1 = owner.post(
            "/api/v1/signals/rules",
            json={"rule_id": "R_SEQ", "version": 1, "conditions": {"max_precip_probability": 0.3}},
        )
        assert create_v1.status_code == 200
        skip = owner.post(
            "/api/v1/signals/rules",
            json={"rule_id": "R_SEQ", "version": 3, "conditions": {"max_precip_probability": 0.3}},
        )
        assert skip.status_code == 409
        assert skip.json()["error"]["code"] == "rule_version_out_of_order"
        assert skip.json()["error"]["details"]["expected_next_version"] == 2

    def test_organization_isolation_on_rule_selection(self, seeded_db, owner):
        """Farm B sees neither farm A's custom rules nor its windows; the
        seeded DEMO_R1 exists once PER organization by design."""
        created = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_A_ONLY",
                "version": 1,
                "conditions": {"max_precip_probability": 0.3},
            },
        )
        assert created.status_code == 200
        b_client = TestClient(create_app(Settings(database_url=seeded_db)))
        login(b_client, "U_FARM_B_OWNER")
        b_client.headers.update({"X-CSRF-Token": b_client.cookies.get("prairieops_csrf")})
        rules = b_client.get("/api/v1/signals/rules").json()["items"]
        assert not [r for r in rules if r["rule_id"] == "R_A_ONLY"]
        res = b_client.post(
            "/api/v1/signals/windows/evaluate",
            json={"field_ref": "FB1", "rule_id": "R_A_ONLY", "slot_minutes": 30},
        )
        assert res.status_code == 404
        # And farm B never sees farm A's window assessments.
        assert not [w for w in _latest_windows(b_client) if w["field_ref"] == "F1"]


class TestReview02Task2AtomicAndLegacy:
    """Atomic compare-and-set confirmation and legacy pre-p03_0007 rows."""

    def _candidate(self, client):
        _refresh(client)
        ready = client.post(
            "/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"}
        )
        assert ready.status_code == 200, ready.text[:300]
        _evaluate(client, field_ref="F1", slot_minutes=30)
        rows = [
            w
            for w in _latest_windows(client, "F1")
            if w["provenance"] == "FORECAST_CANDIDATE"
            and w["result"] == "ELIGIBLE"
            and not w["stale"]
            and not w["expired"]
        ]
        assert rows
        return rows[0]

    def test_concurrent_confirmation_yields_exactly_one_winner(self, seeded_db):
        import threading

        app = create_app(Settings(database_url=seeded_db))
        clients = []
        for _ in range(2):
            client = TestClient(app)
            login(client, "U_FARM_A_OWNER")
            client.headers.update({"X-CSRF-Token": client.cookies.get("prairieops_csrf")})
            clients.append(client)
        candidate = self._candidate(clients[0])
        payload = {
            "assessment_id": candidate["id"],
            "expected_state_version": candidate["state_version"],
        }
        outcomes: list[tuple[int, str | None]] = []
        barrier = threading.Barrier(2)

        def attempt(client):
            barrier.wait()  # both requests race on the same assessment+version
            res = client.post("/api/v1/signals/windows/confirm", json=payload)
            code = res.json().get("error", {}).get("code") if res.status_code != 200 else None
            outcomes.append((res.status_code, code))

        threads = [threading.Thread(target=attempt, args=(c,)) for c in clients]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        # Exactly one winner; the loser receives an explicit conflict OR a
        # stale-assessment rejection (which one depends on whether it read
        # the row before or after the winner committed — both are honest
        # outcomes; what must NEVER happen is two confirmed windows).
        winners = [(s, c) for s, c in outcomes if s == 200]
        losers = [(s, c) for s, c in outcomes if s != 200]
        assert len(winners) == 1 and len(losers) == 1, outcomes
        assert losers[0] in (
            (409, "window_version_conflict"),
            (422, "confirmation_rejected"),
        ), outcomes

        # Exactly ONE confirmed window exists for the source assessment,
        # and the source was superseded exactly once.
        rows = _latest_windows(clients[0], "F1")
        confirmed = [
            w
            for w in rows
            if w["provenance"] == "USER_CONFIRMED"
            and w["confirmed_from_assessment_id"] == candidate["id"]
        ]
        assert len(confirmed) == 1
        assert confirmed[0]["execution_ready"] is True
        source = [w for w in rows if w["id"] == candidate["id"]]
        assert source and source[0]["stale"]
        assert source[0]["stale_reason"] == "window_confirmed"

    def test_legacy_row_without_provenance_never_execution_ready(self, seeded_db):
        """A row written by the pre-review-01 confirm endpoint (schema
        p03_0006: execution_ready set, no confirmation metadata — the
        post-p03_0007 migrated shape) stays a historical record, never an
        authoritative execution-ready window."""
        client = _client(seeded_db)
        factory = create_session_factory(database_url=seeded_db)
        from api.app.modules.farm.models import Field as FarmField
        from api.app.modules.signals.models import WorkWindowAssessment as Row

        with factory() as session:
            field = session.scalar(_sa_select(FarmField).where(FarmField.ref == "F1"))
            soon = dt.datetime.now(dt.UTC)
            legacy = Row(
                id="legacy-window-0001",
                org_id=field.owner_org_id,
                field_id=field.id,
                rule_id="DEMO_R1",
                rule_version=1,
                slot_start_at=soon + dt.timedelta(hours=1),
                slot_end_at=soon + dt.timedelta(hours=2),
                result="ELIGIBLE",
                reasons_json='["USER_CONFIRMED_WINDOW"]',
                provenance="USER_CONFIRMED",
                signal_state="FRESH",
                readiness_status="READY",
                hard_closures_json="[]",
                assumed_inputs_json="{}",
                execution_ready=True,  # the old endpoint's blind flag
                confirmed_by_user_id=None,
                confirmed_at=None,
                confirmed_from_assessment_id=None,
                origin="DERIVED",
                demo=True,
            )
            session.add(legacy)
            session.commit()

        rows = [w for w in _latest_windows(client, "F1") if w["id"] == "legacy-window-0001"]
        assert rows, "the legacy row remains a readable historical record"
        assert rows[0]["execution_ready"] is False
        assert "incomplete_confirmation_provenance" in rows[0]["eligibility_reasons"]

        # Direct assertion on the shared check P04 will consume.
        from api.app.modules.signals.eligibility import (
            effective_window_eligibility,
        )

        with factory() as session:
            row = session.get(Row, "legacy-window-0001")
            out = effective_window_eligibility(
                row, now=dt.datetime.now(dt.UTC), mode="SYNTHETIC", signal_origin=None
            )
        assert out["execution_ready"] is False
        assert "incomplete_confirmation_provenance" in out["reasons"]


class TestReview02Task3ModeEvidence:
    """Operational evidence follows the configured mode; historical data
    stays visible; the UNAVAILABLE mode grants nothing."""

    def _confirm_valid_window(self, client):
        _refresh(client)
        ready = client.post(
            "/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"}
        )
        assert ready.status_code == 200, ready.text[:300]
        _evaluate(client, field_ref="F1", slot_minutes=30)
        candidate = [
            w
            for w in _latest_windows(client, "F1")
            if w["provenance"] == "FORECAST_CANDIDATE"
            and w["result"] == "ELIGIBLE"
            and not w["stale"]
            and not w["expired"]
        ][0]
        res = client.post(
            "/api/v1/signals/windows/confirm",
            json={
                "assessment_id": candidate["id"],
                "expected_state_version": candidate["state_version"],
            },
        )
        assert res.status_code == 200, res.text[:400]
        return res.json()

    def test_synthetic_confirmation_not_ready_under_public_mode(self, seeded_db):
        owner = _client(seeded_db)  # SYNTHETIC mode
        confirmed = self._confirm_valid_window(owner)
        assert confirmed["execution_ready"] is True

        # Reopen the SAME database under PUBLIC mode.
        public_client = _client(seeded_db, signals_mode="PUBLIC")
        rows = [w for w in _latest_windows(public_client, "F1") if w["id"] == confirmed["id"]]
        assert rows, "the historical confirmation remains traceable"
        assert rows[0]["confirmed_from_assessment_id"] == confirmed["confirmed_from_assessment_id"]
        assert rows[0]["confirmed_at"] == confirmed["confirmed_at"]
        # ...but synthetic evidence is not public operational readiness.
        assert rows[0]["execution_ready"] is False
        assert any(
            "signal_origin_incompatible_with_mode" in r for r in rows[0]["eligibility_reasons"]
        )

    def test_unavailable_mode_cached_visible_but_no_eligibility(self, seeded_db):
        owner = _client(seeded_db)  # SYNTHETIC: refresh leaves a cached signal
        _refresh(owner)
        unavailable = _client(seeded_db, signals_mode="UNAVAILABLE")

        # Cached data remains visible with honest source and provenance.
        current = unavailable.get("/api/v1/signals/current").json()
        assert current["mode"] == "UNAVAILABLE"
        items = [i for i in current["items"] if "state" in i]
        assert items
        assert all(i["source"] == "AgentCraft synthetic demo" for i in items)
        assert all(i["origin"] == "SYNTHETIC" for i in items)

        # But it grants no operational eligibility: every slot UNKNOWN.
        ready = unavailable.post(
            "/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"}
        )
        assert ready.status_code == 200
        body = _evaluate(unavailable, field_ref="F1", slot_minutes=30)
        assert not [g for g in body["slots"] if g["result"] == "ELIGIBLE"]
        assert all(g["result"] == "UNKNOWN" for g in body["slots"])
        assert any("SIGNAL_MISSING" in g["reasons"] for g in body["slots"])

        # And nothing can be confirmed while the source is down: the
        # eligible candidate produced under SYNTHETIC fails revalidation
        # (no covering decision signal in UNAVAILABLE mode).
        candidate = [
            w
            for w in _latest_windows(unavailable, "F1")
            if w["provenance"] == "FORECAST_CANDIDATE"
            and w["result"] == "ELIGIBLE"
            and not w["stale"]
            and not w["expired"]
        ]
        if candidate:
            res = unavailable.post(
                "/api/v1/signals/windows/confirm",
                json={
                    "assessment_id": candidate[0]["id"],
                    "expected_state_version": candidate[0]["state_version"],
                },
            )
            assert res.status_code == 422
            assert res.json()["error"]["code"] == "confirmation_rejected"

    def test_valid_public_origin_data_confirms_under_public_mode(self, seeded_db):
        client = _client(seeded_db, signals_mode="PUBLIC")
        now = clock.utcnow()
        ingest = client.post(
            "/api/v1/signals/public/ingest",
            json={
                "source_name": "ECCC manual download",
                "license": "Open Government Licence – Canada",
                "records": [
                    {
                        "variable": "precip_probability",
                        "value": 0.20,
                        "unit": "fraction",
                        "issued_at": now.isoformat(),
                        "valid_from": (now + dt.timedelta(hours=1)).isoformat(),
                        "valid_to": (now + dt.timedelta(hours=2)).isoformat(),
                    }
                ],
            },
        )
        assert ingest.status_code == 200, ingest.text[:400]
        ready = client.post(
            "/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"}
        )
        assert ready.status_code == 200
        body = _evaluate(
            client,
            field_ref="F1",
            slot_minutes=30,
            window_start=(now + dt.timedelta(hours=1)).isoformat(),
            window_end=(now + dt.timedelta(hours=2)).isoformat(),
        )
        assert [g for g in body["slots"] if g["result"] == "ELIGIBLE"]
        candidate = [
            w
            for w in _latest_windows(client, "F1")
            if w["provenance"] == "FORECAST_CANDIDATE"
            and w["result"] == "ELIGIBLE"
            and not w["stale"]
            and not w["expired"]
        ][0]
        res = client.post(
            "/api/v1/signals/windows/confirm",
            json={
                "assessment_id": candidate["id"],
                "expected_state_version": candidate["state_version"],
            },
        )
        assert res.status_code == 200, res.text[:400]
        assert res.json()["execution_ready"] is True

    def test_per_slot_covering_selection_spans_multiple_signals(self, seeded_db, owner):
        """Two consecutive hourly signals: each slot is judged on the
        sample that actually covers it (previously the second hour fell
        STALE because only the latest signal was used)."""
        ready = owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        assert ready.status_code == 200

        # The synthetic adapter's timing is clock-derived: valid_from is
        # the floored current hour, one hour of validity.
        hour = clock.utcnow().replace(minute=0, second=0, microsecond=0)
        _refresh(owner)  # signal valid [H, H+1)
        clock.set_now(clock.utcnow() + dt.timedelta(hours=1))
        _refresh(owner)  # signal valid [H+1, H+2)

        body = _evaluate(
            owner,
            field_ref="F1",
            slot_minutes=60,
            window_start=hour.isoformat(),
            window_end=(hour + dt.timedelta(hours=2)).isoformat(),
        )
        assert body["readiness_status"] == "READY"
        # Adjacent identical slots group into ONE span covering both hours.
        slots = body["slots"]
        assert len(slots) == 1, slots
        assert slots[0]["slot_start"] == hour.isoformat()
        assert slots[0]["slot_end"] == (hour + dt.timedelta(hours=2)).isoformat()
        assert slots[0]["result"] == "ELIGIBLE"
        assert "SIGNAL_FRESH" in slots[0]["reasons"]
        assert body["stored_count"] == 2

        # Two stored rows, each citing the signal covering ITS OWN slot.
        factory = create_session_factory(database_url=seeded_db)
        from api.app.modules.farm.models import Field as FarmField
        from api.app.modules.signals.models import WorkWindowAssessment as Row

        with factory() as session:
            field = session.scalar(_sa_select(FarmField).where(FarmField.ref == "F1"))
            rows = list(
                session.scalars(
                    _sa_select(Row)
                    .where(Row.field_id == field.id, Row.stale.is_(False))
                    .order_by(Row.slot_start_at)
                )
            )
            assert len(rows) == 2
            assert rows[0].signal_id and rows[1].signal_id
            assert rows[0].signal_id != rows[1].signal_id
            for row in rows:
                sig = session.get(WeatherSignal, row.signal_id)
                assert sig is not None
                # the cited signal fully covers that slot
                assert sig.valid_from <= row.slot_start_at
                assert row.slot_end_at <= sig.valid_to


class TestReview02Task4EvaluationCutoff:
    """The issued-at training cutoff through the real API."""

    def _run(self, client, records, train_count=None, test_count=None):
        payload = {"source": "records", "records": records}
        if train_count is not None:
            payload["train_count"] = train_count
        if test_count is not None:
            payload["test_count"] = test_count
        return client.post("/api/v1/signals/evaluation/run", json=payload)

    def test_counterexample_is_structured_insufficient_not_completed(self, seeded_db, owner):
        # Train labels end 09-04; the holdout forecast was issued 09-03.
        records = [
            {
                "event_time": f"2027-09-{d:02d}T14:00:00Z",
                "issued_at": f"2027-09-{d:02d}T13:00:00Z",
                "label": d % 2,
            }
            for d in range(1, 7)
        ]
        records[4]["issued_at"] = "2027-09-03T12:00:00Z"  # holdout issued early
        res = self._run(owner, records, train_count=4, test_count=2)
        assert res.status_code == 200, res.text[:400]
        body = res.json()
        assert body["status"] == "INSUFFICIENT_DATA"
        assert body["invalid_split"] is True
        assert "available before" in body["insufficient_reason"]
        assert body["train_rate"] is None and body["brier"] is None

    def test_valid_forecast_split_completes_with_cutoff_recorded(self, seeded_db, owner):
        records = [
            {
                "event_time": f"2027-09-{d:02d}T14:00:00Z",
                "issued_at": f"2027-09-{d:02d}T13:00:00Z",
                "label": d % 2,
            }
            for d in range(1, 7)
        ]
        res = self._run(owner, records, train_count=4, test_count=2)
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "COMPLETED"
        assert body["split"]["label_cutoff"] < body["split"]["earliest_holdout_issued_at"]
        assert body["split"]["leakage_free"] is True


class TestPreMergeMaintenanceRuleAuthority:
    """Maintenance case 1: databases from earlier P03 revisions may hold
    SEVERAL active versions of one rule id — only the authoritative
    current version (the highest active one) may grant operational
    eligibility or confirmation."""

    def _legacy_second_version(self, seeded_db, rule_id, version_from=1):
        """Insert a v2 row WITHOUT deactivating v1 — exactly the state a
        database written by the pre-review-02 code would contain."""
        from api.app.modules.signals.models import OperationRule

        factory = create_session_factory(database_url=seeded_db)
        with factory() as session:
            v1 = session.scalar(
                _sa_select(OperationRule).where(
                    OperationRule.rule_id == rule_id, OperationRule.version == version_from
                )
            )
            assert v1 is not None and v1.active
            session.add(
                OperationRule(
                    id=f"rule-legacy-{rule_id}-v2",
                    org_id=v1.org_id,
                    rule_id=rule_id,
                    version=2,
                    operation=v1.operation,
                    crop_codes_json=v1.crop_codes_json,
                    requires_confirmed_readiness=v1.requires_confirmed_readiness,
                    conditions_json=v1.conditions_json,
                    validation_status=v1.validation_status,
                    limitations=v1.limitations,
                    created_by_user_id=v1.created_by_user_id,
                    origin="DERIVED",
                    demo=True,
                    active=True,  # legacy: both versions active
                )
            )
            session.commit()
            return v1.org_id

    def test_older_active_version_cannot_evaluate_or_confirm(self, seeded_db, owner):
        _refresh(owner)
        owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        create_v1 = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_MULTI",
                "version": 1,
                "conditions": {"max_precip_probability": 0.30},
            },
        )
        assert create_v1.status_code == 200
        _evaluate(owner, field_ref="F1", rule_id="R_MULTI", slot_minutes=30)
        candidate = [
            w
            for w in _latest_windows(owner, "F1")
            if w["provenance"] == "FORECAST_CANDIDATE"
            and w["result"] == "ELIGIBLE"
            and not w["stale"]
            and not w["expired"]
        ][0]

        self._legacy_second_version(seeded_db, "R_MULTI")

        # Explicit v1: active in the legacy database but NOT authoritative.
        res = owner.post(
            "/api/v1/signals/windows/evaluate",
            json={"field_ref": "F1", "rule_id": "R_MULTI", "rule_version": 1, "slot_minutes": 30},
        )
        assert res.status_code == 422
        error = res.json()["error"]
        assert error["code"] == "rule_not_active"
        assert error["details"]["active_version"] == 2

        # Default evaluation resolves to the authoritative v2.
        body = _evaluate(owner, field_ref="F1", rule_id="R_MULTI", slot_minutes=30)
        assert body["rule"]["version"] == 2

        # A v1-based ELIGIBLE candidate can no longer be confirmed.
        res = owner.post(
            "/api/v1/signals/windows/confirm",
            json={
                "assessment_id": candidate["id"],
                "expected_state_version": candidate["state_version"],
            },
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "confirmation_rejected"
        assert res.json()["error"]["details"]["authoritative_version"] == 2

        # Historical records stay readable (both versions listed).
        rules = owner.get("/api/v1/signals/rules").json()["items"]
        multi = {r["version"]: r for r in rules if r["rule_id"] == "R_MULTI"}
        assert set(multi) == {1, 2}

    def test_new_version_created_after_legacy_state_fixes_it(self, seeded_db, owner):
        """Creating v3 through the API re-establishes the single-active
        invariant even in a database that already held two active rows."""
        create_v1 = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_MULTI2",
                "version": 1,
                "conditions": {"max_precip_probability": 0.30},
            },
        )
        assert create_v1.status_code == 200
        self._legacy_second_version(seeded_db, "R_MULTI2")
        create_v3 = owner.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_MULTI2",
                "version": 3,
                "conditions": {"max_precip_probability": 0.30},
            },
        )
        assert create_v3.status_code == 200
        assert create_v3.json()["superseded_versions"] == 2
        rules = owner.get("/api/v1/signals/rules").json()["items"]
        active = [r["version"] for r in rules if r["rule_id"] == "R_MULTI2" and r["active"]]
        assert active == [3]


class TestPreMergeMaintenanceSignalBasis:
    """Maintenance case 2: the confirmation response and later window
    listings agree on the actual signal basis; unresolved provenance fails
    closed."""

    def _readiness_only_rule(self, client):
        res = client.post(
            "/api/v1/signals/rules",
            json={
                "rule_id": "R_READINESS",
                "version": 1,
                "conditions": {"freshness_required": False},
            },
        )
        assert res.status_code == 200, res.text[:300]

    def test_readiness_only_confirmation_agrees_between_response_and_listing(self, seeded_db):
        owner = _client(seeded_db)  # SYNTHETIC mode
        self._readiness_only_rule(owner)
        ready = owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        assert ready.status_code == 200
        # Evaluate BEYOND the seeded signal's validity: a readiness-only
        # rule stays ELIGIBLE with no covering signal, so the confirmed
        # window's basis is genuinely signal-less.
        soon = clock.utcnow() + dt.timedelta(hours=3)
        body = _evaluate(
            owner,
            field_ref="F1",
            rule_id="R_READINESS",
            slot_minutes=30,
            window_start=soon.isoformat(),
            window_end=(soon + dt.timedelta(hours=1)).isoformat(),
        )
        assert body["readiness_status"] == "READY"
        assert [g for g in body["slots"] if g["result"] == "ELIGIBLE"]
        candidate = [
            w
            for w in _latest_windows(owner, "F1")
            if w["provenance"] == "FORECAST_CANDIDATE"
            and w["result"] == "ELIGIBLE"
            and w["rule_id"] == "R_READINESS"
            and not w["stale"]
            and not w["expired"]
        ][0]
        factory = create_session_factory(database_url=seeded_db)
        from api.app.modules.signals.models import WorkWindowAssessment as Row

        res = owner.post(
            "/api/v1/signals/windows/confirm",
            json={
                "assessment_id": candidate["id"],
                "expected_state_version": candidate["state_version"],
            },
        )
        assert res.status_code == 200, res.text[:400]
        confirmed = res.json()
        assert confirmed["execution_ready"] is True
        confirmed_id = confirmed["id"]

        # The confirmed row's basis is the ACTUAL revalidated one: this
        # readiness-only rule had no covering signal at confirmation time,
        # so the window is genuinely signal-less (the candidate may have
        # cited ambient cached data for display — the confirmed row does
        # not inherit it).
        with factory() as session:
            confirmed_row = session.get(Row, confirmed_id)
            assert confirmed_row.signal_id is None  # actual recorded basis

        # Later listings agree (still execution-ready, readiness-only
        # basis — including under a different configured mode).
        for mode_client in (_client(seeded_db), _client(seeded_db, signals_mode="PUBLIC")):
            rows = [w for w in _latest_windows(mode_client, "F1") if w["id"] == confirmed_id]
            assert rows, "confirmed window remains listed"
            assert rows[0]["execution_ready"] is True
            assert rows[0]["eligibility_reasons"] == []

    def test_unresolved_signal_origin_fails_closed_in_listings(self, seeded_db, owner):
        """A signal-dependent confirmed window whose signal row is gone
        (deleted reference) is never execution-ready."""
        _refresh(owner)
        owner.post("/api/v1/signals/readiness", json={"field_ref": "F1", "status": "READY"})
        _evaluate(owner, field_ref="F1", slot_minutes=30)
        candidate = [
            w
            for w in _latest_windows(owner, "F1")
            if w["provenance"] == "FORECAST_CANDIDATE"
            and w["result"] == "ELIGIBLE"
            and not w["stale"]
            and not w["expired"]
        ][0]
        res = owner.post(
            "/api/v1/signals/windows/confirm",
            json={
                "assessment_id": candidate["id"],
                "expected_state_version": candidate["state_version"],
            },
        )
        assert res.status_code == 200, res.text[:400]
        confirmed_id = res.json()["id"]

        # The confirmed row cites its revalidated signal; the listing and
        # the response agreed at confirmation time.
        factory = create_session_factory(database_url=seeded_db)
        from api.app.modules.signals.models import WorkWindowAssessment as Row

        with factory() as session:
            row = session.get(Row, confirmed_id)
            assert row.signal_id is not None
            sig = session.get(WeatherSignal, row.signal_id)
            assert sig is not None
            assert sig.origin == "SYNTHETIC"

        # Simulate the unresolved state: the referenced signal is gone.
        with factory() as session:
            sig = session.get(WeatherSignal, row.signal_id)
            session.delete(sig)
            session.commit()

        rows = [w for w in _latest_windows(owner, "F1") if w["id"] == confirmed_id]
        assert rows
        assert rows[0]["execution_ready"] is False
        assert "signal_origin_unresolved" in rows[0]["eligibility_reasons"]
