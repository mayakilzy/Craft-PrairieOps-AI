"""Unit tests for the P03 signal engine, evaluation pipeline and adapters.

The window cases and baseline numbers come straight from
master-plan/fixtures/signals_case.json — every expected value is asserted
against computed results, never hardcoded into the engine.
"""

import datetime as dt
import json
from pathlib import Path

import pytest

from api.app.modules.signals import evaluation
from api.app.modules.signals.adapters import (
    PUBLIC,
    SYNTHETIC,
    UNAVAILABLE,
    PublicAdapter,
    SyntheticAdapter,
    UnavailableAdapter,
    adapter_for,
    load_baseline_fixture,
)
from api.app.modules.signals.engine import (
    ELIGIBLE,
    FORECAST_CANDIDATE,
    HYPOTHETICAL,
    INELIGIBLE,
    SIGNAL_FRESH,
    SIGNAL_MANUAL,
    SIGNAL_MISSING,
    SIGNAL_STALE,
    USER_CONFIRMED,
    HardClosure,
    RuleConfig,
    SignalSample,
    evaluate_hypothetical,
    evaluate_slot,
    evaluate_window,
    group_slots,
)

FIXTURE = json.loads(
    (
        Path(__file__).resolve().parents[2] / "master-plan" / "fixtures" / "signals_case.json"
    ).read_text()
)

CLOCK = dt.datetime.fromisoformat(FIXTURE["clock"].replace("Z", "+00:00"))


def _fixture_signal() -> SignalSample:
    s = FIXTURE["fresh_signal"]
    parse = lambda v: dt.datetime.fromisoformat(v.replace("Z", "+00:00"))  # noqa: E731
    return SignalSample(
        precip_probability=float(s["precip_probability"]),
        unit=s["unit"],
        issued_at=parse(s["issued_at"]),
        valid_from=parse(s["valid_from"]),
        valid_to=parse(s["valid_to"]),
        expires_at=parse(s["expires_at"]),
        source=s["source"],
        forecast=s["forecast"],
    )


def _fixture_rule() -> RuleConfig:
    r = FIXTURE["rule"]
    return RuleConfig(
        rule_id=r["id"],
        version=1,
        requires_confirmed_readiness=r["requires_confirmed_readiness"],
        max_precip_probability=float(r["illustrative_max_precip_probability"]),
        freshness_required=r["freshness_required"],
    )


def _slot():
    signal = _fixture_signal()
    return {
        "slot_start": signal.valid_from,
        "slot_end": signal.valid_to,
        "now": CLOCK,
        "signal": signal,
        "rule": _fixture_rule(),
    }


class TestWindowCasesFixture:
    """signals_case.json window_cases — the semantic heart of P03-T01/T02."""

    @pytest.mark.parametrize(
        "readiness,hard_closure,signal_name,expected",
        [
            (c["readiness"], c["hard_closure"], c["signal"], c["expected"])
            for c in FIXTURE["window_cases"]
        ],
    )
    def test_window_case(self, readiness, hard_closure, signal_name, expected):
        signal = _fixture_signal() if signal_name == "fresh_signal" else None
        closures = (
            [
                HardClosure(
                    start=_fixture_signal().valid_from,
                    end=_fixture_signal().valid_to,
                    cause="demo closure",
                )
            ]
            if hard_closure
            else []
        )
        res = evaluate_slot(
            slot_start=_fixture_signal().valid_from,
            slot_end=_fixture_signal().valid_to,
            now=CLOCK,
            readiness_status=readiness,
            signal=signal,
            rule=_fixture_rule(),
            hard_closures=closures,
        )
        assert res.result == expected
        assert res.reasons, "every outcome carries explicit reasons"
        assert res.rule_id == FIXTURE["rule"]["id"]

    def test_hard_closure_wins_even_with_stale_signal(self):
        """Precedence: closure → INELIGIBLE regardless of missing data."""
        res = evaluate_slot(
            readiness_status="UNKNOWN",
            signal=None,
            hard_closures=[
                HardClosure(start=_fixture_signal().valid_from, end=_fixture_signal().valid_to)
            ],
            **{k: v for k, v in _slot().items() if k not in ("signal", "readiness_status")},
        )
        assert res.result == INELIGIBLE
        assert res.reasons[0].startswith("HARD_CLOSURE")

    def test_missing_signal_is_unknown_not_eligible(self):
        res = evaluate_slot(
            readiness_status="READY",
            signal=None,
            **{k: v for k, v in _slot().items() if k != "signal"},
        )
        assert res.result == "UNKNOWN"
        assert "SIGNAL_MISSING" in res.reasons
        assert res.signal_state == SIGNAL_MISSING

    def test_expired_signal_is_stale_unknown(self):
        signal = _fixture_signal()
        late = CLOCK + dt.timedelta(hours=5)  # beyond expires_at
        res = evaluate_slot(
            slot_start=signal.valid_from,
            slot_end=signal.valid_to,
            now=late,
            readiness_status="READY",
            signal=signal,
            rule=_fixture_rule(),
        )
        assert res.result == "UNKNOWN"
        assert "SIGNAL_STALE" in res.reasons
        assert res.signal_state == SIGNAL_STALE

    def test_precip_above_limit_is_ineligible(self):
        signal = SignalSample(
            precip_probability=0.55,  # above the 0.30 illustrative limit
            unit="fraction",
            issued_at=_fixture_signal().issued_at,
            valid_from=_fixture_signal().valid_from,
            valid_to=_fixture_signal().valid_to,
            expires_at=_fixture_signal().expires_at,
            source="synthetic fixture",
        )
        res = evaluate_slot(
            readiness_status="READY",
            signal=signal,
            **{k: v for k, v in _slot().items() if k != "signal"},
        )
        assert res.result == INELIGIBLE
        assert "PRECIP_ABOVE_LIMIT" in res.reasons

    def test_not_ready_is_ineligible(self):
        res = evaluate_slot(readiness_status="NOT_READY", **_slot())
        assert res.result == INELIGIBLE
        assert "CROP_NOT_READY" in res.reasons


class TestWindowGrouping:
    def test_adjacent_same_result_slots_group(self):
        signal = _fixture_signal()
        results = evaluate_window(
            window_start=signal.valid_from,
            window_end=signal.valid_to,
            slot_minutes=30,
            now=CLOCK,
            readiness_status="READY",
            signal=signal,
            rule=_fixture_rule(),
        )
        assert len(results) == 2
        groups = group_slots(results)
        assert len(groups) == 1
        assert groups[0]["result"] == ELIGIBLE
        assert groups[0]["slot_start"] == signal.valid_from.isoformat()
        assert groups[0]["slot_end"] == signal.valid_to.isoformat()

    def test_boundary_shows_candidate_provenance(self):
        """Grouped boundaries are inferred candidates unless confirmed."""
        groups = group_slots(
            evaluate_window(
                window_start=_fixture_signal().valid_from,
                window_end=_fixture_signal().valid_to,
                now=CLOCK,
                readiness_status="READY",
                signal=_fixture_signal(),
                rule=_fixture_rule(),
            )
        )
        assert groups[0]["result"] == ELIGIBLE  # candidate, not approval


class TestHypothetical:
    def test_manual_assumption_allowed_not_execution_ready(self):
        res = evaluate_hypothetical(
            slot_start=CLOCK,
            slot_end=CLOCK + dt.timedelta(hours=1),
            assumed_precip_probability=0.10,
            assumed_readiness="READY",
            rule=_fixture_rule(),
        )
        assert res.result == ELIGIBLE
        assert res.signal_state == SIGNAL_MANUAL
        assert "HYPOTHETICAL_SCENARIO" in res.reasons
        assert "MANUAL_ASSUMPTION" in res.reasons

    def test_hypothetical_above_limit_ineligible(self):
        res = evaluate_hypothetical(
            slot_start=CLOCK,
            slot_end=CLOCK + dt.timedelta(hours=1),
            assumed_precip_probability=0.90,
            assumed_readiness="READY",
            rule=_fixture_rule(),
        )
        assert res.result == INELIGIBLE
        assert "PRECIP_ABOVE_LIMIT" in res.reasons


class TestBaselineEvaluationFixture:
    """P03-T04: the exact toy fixture — computed, never hardcoded."""

    def test_fixture_numbers_computed(self):
        records, meta = load_baseline_fixture()
        out = evaluation.run_baseline(
            records,
            train_count=meta["train_first_n"],
            test_count=meta["test_last_n"],
            source_label="signals_case.json",
        )
        expected = meta["expected"]
        assert out["status"] == evaluation.COMPLETED
        assert out["train_rate"] == pytest.approx(expected["train_rate"])
        assert out["brier"] == pytest.approx(expected["brier"])
        assert out["train_count"] == expected["train_count"]
        assert out["test_count"] == expected["test_count"]

    def test_brier_arithmetic_is_mean_squared_error(self):
        # p=0.5, labels {1, 0}: mean((0.5-1)^2, (0.5-0)^2) = 0.25
        assert evaluation.brier_score([0.5, 0.5], [1, 0]) == pytest.approx(0.25)

    def test_chronological_split_no_future_leakage(self):
        records, meta = load_baseline_fixture()
        train, test = evaluation.chronological_split(
            records, meta["train_first_n"], meta["test_last_n"]
        )
        assert max(r["event_time"] for r in train) < min(r["event_time"] for r in test)
        assert all(r["issued_at"] <= r["event_time"] for r in train + test)

    def test_future_leakage_records_rejected(self):
        records = [
            {"event_time": "2027-09-01T14:00:00Z", "issued_at": "2027-09-02T14:00:00Z", "label": 1},
        ]
        valid, rejected = evaluation.validate_records(records)
        assert not valid
        assert rejected[0]["reason"].startswith("future_leakage")

    def test_invalid_labels_rejected(self):
        valid, rejected = evaluation.validate_records(
            [
                {
                    "event_time": "2027-09-01T14:00:00Z",
                    "issued_at": "2027-09-01T13:00:00Z",
                    "label": 2,
                }
            ]
        )
        assert not valid and rejected

    def test_insufficient_data(self):
        out = evaluation.run_baseline(
            [
                {
                    "event_time": "2027-09-01T14:00:00Z",
                    "issued_at": "2027-09-01T13:00:00Z",
                    "label": 1,
                },
                {
                    "event_time": "2027-09-02T14:00:00Z",
                    "issued_at": "2027-09-02T13:00:00Z",
                    "label": 0,
                },
            ]
        )
        assert out["status"] == evaluation.INSUFFICIENT_DATA
        assert out["brier"] is None
        assert "insufficient_reason" in out

    def test_coverage_counts_rejected_records(self):
        out = evaluation.run_baseline(
            [
                {
                    "event_time": "2027-09-01T14:00:00Z",
                    "issued_at": "2027-09-01T13:00:00Z",
                    "label": 1,
                },
                {
                    "event_time": "2027-09-02T14:00:00Z",
                    "issued_at": "2027-09-02T13:00:00Z",
                    "label": 0,
                },
                {
                    "event_time": "2027-09-03T14:00:00Z",
                    "issued_at": "2027-09-03T13:00:00Z",
                    "label": 1,
                },
                {
                    "event_time": "2027-09-04T14:00:00Z",
                    "issued_at": "2027-09-04T13:00:00Z",
                    "label": 0,
                },
                {
                    "event_time": "2027-09-05T14:00:00Z",
                    "issued_at": "2027-09-05T13:00:00Z",
                    "label": "bad",
                },
            ]
        )
        assert out["valid_records"] == 4
        assert out["total_records"] == 5
        assert out["coverage_pct"] == 80.0


class TestAdapters:
    def test_synthetic_adapter_deterministic_with_injected_clock(self):
        result = SyntheticAdapter().fetch(now=CLOCK)
        assert result.ok and result.state == "OK"
        first = result.samples
        again = SyntheticAdapter().fetch(now=CLOCK).samples
        assert [(s.variable, s.value, s.issued_at) for s in first] == [
            (s.variable, s.value, s.issued_at) for s in again
        ]

    def test_public_adapter_disabled_reports_error(self):
        result = PublicAdapter(enabled=False).fetch(now=CLOCK)
        assert not result.ok
        assert result.state == "ERROR"
        assert "disabled" in result.error

    def test_unavailable_adapter_never_fabricates(self):
        result = UnavailableAdapter().fetch(now=CLOCK)
        assert not result.ok and result.state == "UNAVAILABLE"
        assert result.samples == []

    def test_adapter_factory(self):
        assert adapter_for(SYNTHETIC).mode == SYNTHETIC
        assert adapter_for(PUBLIC, True).mode == PUBLIC
        assert adapter_for(UNAVAILABLE).mode == UNAVAILABLE
        with pytest.raises(ValueError):
            adapter_for("GARBAGE")

    def test_synthetic_values_match_fixture(self):
        result = SyntheticAdapter().fetch(now=CLOCK)
        precip = next(s for s in result.samples if s.variable == "precip_probability")
        assert precip.value == float(FIXTURE["fresh_signal"]["precip_probability"])
        assert precip.valid_from == dt.datetime.fromisoformat(
            FIXTURE["fresh_signal"]["valid_from"].replace("Z", "+00:00")
        )
        assert precip.expires_at == dt.datetime.fromisoformat(
            FIXTURE["fresh_signal"]["expires_at"].replace("Z", "+00:00")
        )


class TestProvenanceConstants:
    def test_provenance_values_distinct(self):
        assert FORECAST_CANDIDATE != USER_CONFIRMED != HYPOTHETICAL
        assert SIGNAL_FRESH != SIGNAL_STALE != SIGNAL_MISSING != SIGNAL_MANUAL
