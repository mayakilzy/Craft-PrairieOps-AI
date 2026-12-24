"""P05 economics comparator unit tests — exact fixture arithmetic
(master-plan/fixtures/economics_case.json, ENGINES §5.1) and structured
validation."""

import json
from pathlib import Path

import pytest

from api.app.modules.economics.comparator import EconomicsInvalid, compare_economics

FIXTURE = json.loads(
    (
        Path(__file__).resolve().parents[2] / "master-plan" / "fixtures" / "economics_case.json"
    ).read_text()
)


def _compare(p, baseline=None, alternative=None, **overrides):
    """Fixture-shaped comparison: sides may be overridden wholesale."""
    if baseline is None:
        baseline = {"exposed_ac": FIXTURE["baseline"]["exposed_ac"]}
    if alternative is None:
        alternative = {
            "exposed_ac": FIXTURE["alternative"]["exposed_ac"],
            "incremental_service_cad": float(FIXTURE["alternative"]["incremental_service_cad"]),
        }
    return compare_economics(
        baseline=baseline,
        alternative=alternative,
        unit_loss_cad_per_ac=float(FIXTURE["assumed_conditional_loss_cad_per_ac"]),
        event_probability=p,
        **overrides,
    )


class TestFixtureArithmetic:
    """P05-T01 / P05-T02: the comparator reproduces every fixture number."""

    def test_all_fixture_cases(self):
        for case in FIXTURE["cases"]:
            p = case["event_probability"]
            expected = case["expected"]
            result = _compare(p)
            assert result["baseline"]["total_cad"] == expected["baseline_cad"], p
            assert result["alternative"]["total_cad"] == expected["alternative_cad"], p
            assert result["modeled_advantage_cad"] == expected["modeled_advantage_cad"], p

    def test_case_p_04(self):
        result = _compare("0.40")
        assert result["baseline"]["total_cad"] == "6400.00"
        assert result["alternative"]["total_cad"] == "5100.00"
        assert result["modeled_advantage_cad"] == "1300.00"

    def test_case_p_10(self):
        result = _compare("0.10")
        assert result["baseline"]["total_cad"] == "1600.00"
        assert result["alternative"]["total_cad"] == "3900.00"
        assert result["modeled_advantage_cad"] == "-2300.00"

    def test_case_p_zero(self):
        result = _compare(0)
        assert result["baseline"]["total_cad"] == "0.00"
        assert result["alternative"]["total_cad"] == "3500.00"
        assert result["modeled_advantage_cad"] == "-3500.00"

    def test_break_even_probability(self):
        result = _compare("0.40")
        be = result["break_even"]
        expected = float(FIXTURE["expected_break_even_probability"])
        assert be["status"] == "OK"
        assert abs(float(be["break_even_probability"]) - expected) <= float(
            FIXTURE["absolute_probability_tolerance"]
        )

    def test_modeled_advantage_is_labeled_not_observed(self):
        result = _compare("0.40")
        assert "NOT an observed or realized saving" in result["modeled_advantage_note"]

    def test_expected_loss_components(self):
        result = _compare("0.40")
        # 0.4 × 400 × 40 = 6400 expected loss, no incremental service cost
        assert result["baseline"]["expected_loss_cad"] == "6400.00"
        assert result["baseline"]["incremental_service_cad"] == "0.00"
        # alternative: 0.4 × 100 × 40 = 1600 loss + 3500 service
        assert result["alternative"]["expected_loss_cad"] == "1600.00"
        assert result["alternative"]["incremental_service_cad"] == "3500.00"


class TestSensitivity:
    def test_sensitivity_grid(self):
        result = _compare("0.40", sensitivity_probabilities=["0", "0.10", "0.40", "0.2916666667"])
        table = {row["event_probability"]: row for row in result["sensitivity"]}
        assert table["0"]["modeled_advantage_cad"] == "-3500.00"
        assert table["0.10"]["modeled_advantage_cad"] == "-2300.00"
        assert table["0.40"]["modeled_advantage_cad"] == "1300.00"
        # at the break-even probability the modeled costs are (almost) equal
        assert abs(float(table["0.2916666667"]["modeled_advantage_cad"])) <= 0.01

    def test_invalid_sensitivity_probability_rejected(self):
        with pytest.raises(EconomicsInvalid, match=r"within \[0, 1\]"):
            _compare("0.40", sensitivity_probabilities=["1.5"])


class TestValidation:
    """P05-T03: invalid inputs are rejected with structured errors."""

    def test_negative_cost_rejected(self):
        with pytest.raises(EconomicsInvalid, match="nonnegative"):
            _compare("0.40", baseline={"exposed_ac": 400, "incremental_service_cad": -1})

    def test_negative_unit_loss_rejected(self):
        with pytest.raises(EconomicsInvalid, match="nonnegative"):
            compare_economics(
                baseline={"exposed_ac": 400},
                alternative={"exposed_ac": 100},
                unit_loss_cad_per_ac=-5,
                event_probability=0.4,
            )

    def test_invalid_probability_rejected(self):
        with pytest.raises(EconomicsInvalid, match=r"within \[0, 1\]"):
            _compare("1.5")

    def test_negative_exposure_rejected(self):
        with pytest.raises(EconomicsInvalid, match="nonnegative"):
            compare_economics(
                baseline={"exposed_ac": -1},
                alternative={"exposed_ac": 100},
                unit_loss_cad_per_ac=40,
                event_probability=0.4,
            )

    def test_scenarios_must_sum_to_one(self):
        with pytest.raises(EconomicsInvalid, match="sum to 1"):
            compare_economics(
                baseline={"exposed_ac": 400},
                alternative={"exposed_ac": 100, "incremental_service_cad": 3500},
                unit_loss_cad_per_ac=40,
                scenarios=[
                    {"id": "dry", "event_probability": 0.5},
                    {"id": "wet", "event_probability": 0.4},
                ],
            )

    def test_scenario_set_weighted_totals(self):
        result = compare_economics(
            baseline={"exposed_ac": 400},
            alternative={"exposed_ac": 100, "incremental_service_cad": 3500},
            unit_loss_cad_per_ac=40,
            scenarios=[
                # mutually exclusive outcomes: the exposures live IN each
                # scenario (nothing is exposed in the no-event outcome)
                {
                    "id": "no-event",
                    "event_probability": 0.6,
                    "baseline_exposed_ac": 0,
                    "alternative_exposed_ac": 0,
                },
                {
                    "id": "event",
                    "event_probability": 0.4,
                    "baseline_exposed_ac": 400,
                    "alternative_exposed_ac": 100,
                },
            ],
        )
        # baseline: 0.6×0 + 0.4×6400 = 2560; alternative: 0.6×3500 + 0.4×5100 = 4140
        assert result["baseline"]["total_cad"] == "2560.00"
        assert result["alternative"]["total_cad"] == "4140.00"

    def test_zero_exposure_difference_no_break_even(self):
        result = compare_economics(
            baseline={"exposed_ac": 400},
            alternative={"exposed_ac": 400, "incremental_service_cad": 100},
            unit_loss_cad_per_ac=40,
            event_probability=0.4,
        )
        assert result["break_even"]["status"] == "NOT_APPLICABLE"
        assert result["break_even"]["break_even_probability"] is None

    def test_break_even_outside_range_reported(self):
        # added cost 20000 / (300 × 40 = 12000) = 1.667 → outside [0, 1]
        result = compare_economics(
            baseline={"exposed_ac": 400},
            alternative={"exposed_ac": 100, "incremental_service_cad": 20000},
            unit_loss_cad_per_ac=40,
            event_probability=0.4,
        )
        assert result["break_even"]["status"] == "NO_FEASIBLE_BREAK_EVEN"

    def test_boolean_and_nan_rejected(self):
        base = {
            "baseline": {"exposed_ac": 400},
            "alternative": {"exposed_ac": 100, "incremental_service_cad": 3500},
            "unit_loss_cad_per_ac": 40,
            "event_probability": "0.40",
        }
        with pytest.raises(EconomicsInvalid):
            compare_economics(
                **{**base, "alternative": {"exposed_ac": 100, "incremental_service_cad": True}}
            )
        with pytest.raises(EconomicsInvalid):
            compare_economics(**{**base, "baseline": {"exposed_ac": float("nan")}})

    def test_both_probability_kinds_rejected(self):
        with pytest.raises(EconomicsInvalid, match="not both"):
            _compare("0.40", scenarios=[{"id": "a", "event_probability": 1}])
