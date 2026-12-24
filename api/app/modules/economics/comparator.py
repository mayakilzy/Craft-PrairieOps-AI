"""P05 economics comparator (ENGINES §5.1) — pure Decimal/cents CAD
arithmetic, independent of the planner fixture.

For one illustrative conditional loss event (a DEFINED damaging outcome,
not merely rainfall):
    expected_loss   = p_event × exposed_ac × assumed_loss_CAD_per_ac
    total           = incremental_service_cad + expected_loss
    modeled_advantage = baseline_total − alternative_total
        (a MODELED difference — never a realized/observed saving)
    break_even_p    = added_cost / ((exposed_b − exposed_a) × unit_loss)
        zero/nonpositive denominator → NOT APPLICABLE; a value outside
        [0, 1] → no feasible break-even within the probability range.

Every modeled output carries its assumptions, omitted categories and
method; nothing is silently defaulted. Cost/time for the same event is
counted once (no double counting); fixed costs enter only when compared
consistently.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

TWO_PLACES = Decimal("0.01")
PROBABILITY_SUM_TOLERANCE = Decimal("0.000001")

COMPARATOR_METHOD = (
    "expected_loss = p × exposed_ac × assumed_loss_CAD_per_ac; "
    "total = incremental_service_cad + expected_loss; "
    "modeled_advantage = baseline_total − alternative_total (MODELED, "
    "not an observed saving)"
)


class EconomicsInvalid(ValueError):
    """Structured invalid economics input (rejected with 422)."""

    def __init__(self, reason: str, details: dict | None = None):
        super().__init__(reason)
        self.reason = reason
        self.details = details or {}


def _decimal(value, name: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise EconomicsInvalid(f"{name} must be a number")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise EconomicsInvalid(f"{name} must be a number") from None
    if not number.is_finite():
        raise EconomicsInvalid(f"{name} must be finite")
    return number


def _money(value, name: str) -> Decimal:
    number = _decimal(value, name)
    if number < 0:
        raise EconomicsInvalid(f"{name} must be nonnegative")
    return number.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _quantity(value, name: str) -> Decimal:
    number = _decimal(value, name)
    if number < 0:
        raise EconomicsInvalid(f"{name} must be nonnegative")
    return number


def _probability(value) -> Decimal:
    number = _decimal(value, "event_probability")
    if not 0 <= number <= 1:
        raise EconomicsInvalid("event_probability must be within [0, 1]")
    return number


def _cents(value: Decimal) -> str:
    return str(value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP))


def _alternative_totals(
    exposed_ac: Decimal, incremental_service_cad: Decimal, unit_loss: Decimal, p: Decimal
) -> Decimal:
    expected_loss = (p * exposed_ac * unit_loss).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    return incremental_service_cad + expected_loss


def _break_even(
    baseline_exposed: Decimal,
    alternative_exposed: Decimal,
    unit_loss: Decimal,
    added_cost: Decimal,
) -> dict:
    denominator = (baseline_exposed - alternative_exposed) * unit_loss
    if denominator == 0:
        return {
            "break_even_probability": None,
            "status": "NOT_APPLICABLE",
            "note": "zero exposure difference (or zero unit loss): no applicable "
            "break-even under these inputs",
        }
    value = added_cost / denominator
    if value < 0 or value > 1:
        return {
            "break_even_probability": None,
            "status": "NO_FEASIBLE_BREAK_EVEN",
            "note": f"the computed break-even ({value:.6f}) lies outside the "
            "probability range [0, 1]",
        }
    return {
        "break_even_probability": str(value.quantize(Decimal("0.0000000001"))),
        "status": "OK",
        "note": "probability where the modeled costs are equal",
    }


def compare_economics(
    *,
    baseline: dict,
    alternative: dict,
    unit_loss_cad_per_ac,
    event_probability=None,
    scenarios: list[dict] | None = None,
    sensitivity_probabilities: list | None = None,
    other_costs_note: str | None = None,
) -> dict:
    """Compare two alternatives for one defined conditional loss event
    (or a validated mutually exclusive scenario set). Pure function; all
    money is Decimal CAD cents. Returns totals, the modeled advantage
    (explicitly NOT an observed saving), break-even and sensitivity with
    assumptions and omitted categories."""
    if scenarios is not None and event_probability is not None:
        raise EconomicsInvalid(
            "supply either event_probability or a mutually exclusive scenario set, not both"
        )

    def _side(side: dict, label: str) -> tuple[Decimal, Decimal, dict]:
        if not isinstance(side, dict):
            raise EconomicsInvalid(f"{label} must be an object")
        exposed = _quantity(side.get("exposed_ac", 0), f"{label}.exposed_ac")
        service = _money(side.get("incremental_service_cad", 0), f"{label}.incremental_service_cad")
        return exposed, service, dict(side)

    b_exposed, b_service, b_raw = _side(baseline, "baseline")
    a_exposed, a_service, a_raw = _side(alternative, "alternative")
    unit_loss = _money(unit_loss_cad_per_ac, "assumed_conditional_loss_cad_per_ac")

    # Mutually exclusive scenario set: probabilities must sum to 1 within
    # the tolerance — never silently normalized (ENGINES §4).
    weighted: list[dict] = []
    if scenarios is not None:
        if not scenarios:
            raise EconomicsInvalid("a scenario set needs at least one scenario")
        seen: set[str] = set()
        total_p = Decimal(0)
        baseline_expected = Decimal(0)
        alternative_expected = Decimal(0)
        for index, s in enumerate(scenarios):
            if not isinstance(s, dict):
                raise EconomicsInvalid("each scenario must be an object")
            sid = str(s.get("id") or f"s{index}")
            if sid in seen:
                raise EconomicsInvalid(f"duplicate scenario id {sid}")
            seen.add(sid)
            p = _probability(s.get("event_probability"))
            b_exp = _quantity(
                s.get("baseline_exposed_ac", b_exposed), f"scenario {sid}.baseline_exposed_ac"
            )
            a_exp = _quantity(
                s.get("alternative_exposed_ac", a_exposed),
                f"scenario {sid}.alternative_exposed_ac",
            )
            b_cost = _money(
                s.get("baseline_incremental_service_cad", b_service),
                f"scenario {sid}.baseline_incremental_service_cad",
            )
            a_cost = _money(
                s.get("alternative_incremental_service_cad", a_service),
                f"scenario {sid}.alternative_incremental_service_cad",
            )
            total_p += p
            b_total = _alternative_totals(b_exp, b_cost, unit_loss, p)
            a_total = _alternative_totals(a_exp, a_cost, unit_loss, p)
            baseline_expected += p * b_total
            alternative_expected += p * a_total
            weighted.append(
                {
                    "id": sid,
                    "probability": str(p),
                    "baseline_cad": _cents(b_total),
                    "alternative_cad": _cents(a_total),
                }
            )
        if abs(total_p - 1) > PROBABILITY_SUM_TOLERANCE:
            raise EconomicsInvalid(
                "scenario probabilities must sum to 1 (they are mutually "
                "exclusive — no silent normalization)",
                {"sum": str(total_p)},
            )
        baseline_total = baseline_expected.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        alternative_total = alternative_expected.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        probability_input = {"kind": "scenario_set", "scenarios": weighted}
    else:
        p = _probability(event_probability if event_probability is not None else 0)
        baseline_total = _alternative_totals(b_exposed, b_service, unit_loss, p)
        alternative_total = _alternative_totals(a_exposed, a_service, unit_loss, p)
        probability_input = {"kind": "single_event", "event_probability": str(p)}

    difference = (baseline_total - alternative_total).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    # added cost = the alternative's additional fixed/service spend over
    # the baseline's (other costs equal and excluded when not supplied).
    added_cost = a_service - b_service
    break_even = _break_even(b_exposed, a_exposed, unit_loss, added_cost)

    sensitivity: list[dict] = []
    for sp in sensitivity_probabilities or []:
        p = _probability(sp)
        sensitivity.append(
            {
                "event_probability": str(p),
                "baseline_cad": _cents(_alternative_totals(b_exposed, b_service, unit_loss, p)),
                "alternative_cad": _cents(_alternative_totals(a_exposed, a_service, unit_loss, p)),
                "modeled_advantage_cad": _cents(
                    _alternative_totals(b_exposed, b_service, unit_loss, p)
                    - _alternative_totals(a_exposed, a_service, unit_loss, p)
                ),
            }
        )

    return {
        "currency": "CAD",
        "probability": probability_input,
        "baseline": {
            "exposed_ac": str(b_exposed),
            "incremental_service_cad": _cents(b_service),
            "expected_loss_cad": _cents(baseline_total - b_service),
            "total_cad": _cents(baseline_total),
        },
        "alternative": {
            "exposed_ac": str(a_exposed),
            "incremental_service_cad": _cents(a_service),
            "expected_loss_cad": _cents(alternative_total - a_service),
            "total_cad": _cents(alternative_total),
        },
        "modeled_advantage_cad": _cents(difference),
        "modeled_advantage_note": (
            "positive = the alternative is modeled cheaper under these "
            "assumptions; this is NOT an observed or realized saving"
        ),
        "break_even": break_even,
        "sensitivity": sensitivity,
        "assumptions": {
            "assumed_conditional_loss_cad_per_ac": _cents(unit_loss),
            "event": "illustrative defined loss event (not rainfall probability)",
            "other_costs": other_costs_note or "equal and excluded in both alternatives",
            "method": COMPARATOR_METHOD,
            "omitted_categories": [
                "labour/hours not supplied",
                "fuel/distance not supplied",
                "hauling, drying/handling not supplied",
                "yield/quality loss not modeled",
            ],
        },
    }
