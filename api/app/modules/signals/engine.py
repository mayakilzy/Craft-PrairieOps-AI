"""Pure slot-window evaluator (ENGINES.md §2.2, P03-T01/T02/T03).

No database, no clock side effects: every input is explicit so the fixture
cases in master-plan/fixtures/signals_case.json run deterministically as
unit tests. Results are decision support with reasons and provenance —
never an agronomic certification or automatic authorization.

Review-01 hard rules (Task 1):
- Stale or missing REQUIRED signals never produce operational eligibility,
  even when the rule disables freshness checking (the flag only widens
  which rules can run without a signal at all, never without a signal they
  themselves consume).
- Unknown readiness never grants eligibility under either readiness flag.
- A signal must COVER the complete slot, not merely overlap it.
- Signals issued after the evaluation time are not fresh evidence.
- Expiry boundary: a signal is stale at ``now >= expires_at`` (the same
  boundary the API read path uses).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field

from ...clock import as_utc

ELIGIBLE = "ELIGIBLE"
INELIGIBLE = "INELIGIBLE"
UNKNOWN = "UNKNOWN"

# Provenance separates forecast candidates from user-confirmed windows and
# hypothetical assumptions (ENGINES §2.2 step 3; only the confirmed kind is
# execution-oriented, and even that is not an automatic approval).
FORECAST_CANDIDATE = "FORECAST_CANDIDATE"
USER_CONFIRMED = "USER_CONFIRMED"
HYPOTHETICAL = "HYPOTHETICAL"

SIGNAL_FRESH = "FRESH"
SIGNAL_STALE = "STALE"
SIGNAL_MISSING = "MISSING"
SIGNAL_MANUAL = "MANUAL_ASSUMPTION"

DEFAULT_SLOT_MINUTES = 60

# Practical documented slot limit for one evaluation request (review-01
# Task 1): 480 hourly slots = 20 days, or 5 days at 15-minute granularity.
# Larger windows are rejected with a structured error at the API.
MAX_SLOTS = 480


class WindowError(ValueError):
    """Malformed or unreasonably large evaluation window (Task 1).

    Raised by :func:`evaluate_window`; the API layer translates it into a
    structured 422 validation error, never a 500.
    """


@dataclass
class SignalSample:
    """Normalized signal snapshot used by the evaluator (ENGINES §2.1)."""

    precip_probability: float | None
    unit: str
    issued_at: dt.datetime
    valid_from: dt.datetime
    valid_to: dt.datetime
    expires_at: dt.datetime
    source: str
    forecast: bool = True
    signal_id: str | None = None


@dataclass
class RuleConfig:
    """Versioned rule inputs (ENGINES §2.2): thresholds come from the rule
    record, are labeled illustrative until confirmed, and are never
    universal agronomic guidance. ``operation`` and ``crop_codes`` carry the
    rule's applicable scope (enforced by the API before evaluation)."""

    rule_id: str
    version: int
    requires_confirmed_readiness: bool = True
    max_precip_probability: float | None = None
    freshness_required: bool = True
    operation: str = "HARVEST"
    crop_codes: list[str] = field(default_factory=lambda: ["*"])

    def signal_required(self) -> bool:
        """A rule requires its signal when it consumes the signal value or
        explicitly demands freshness. Disabling freshness cannot un-require
        a signal the rule itself decides on."""
        return self.freshness_required or self.max_precip_probability is not None

    def applies_to(self, *, crop_code: str, operation: str) -> bool:
        """Rule scope: the operation must match and the field's crop must
        be listed (or the rule must use the '*' wildcard)."""
        return operation == self.operation and (
            "*" in self.crop_codes or crop_code in self.crop_codes
        )


@dataclass
class HardClosure:
    """A hard closed interval (maintenance, road ban…). Hard closures take
    precedence over every other input (P03-T01)."""

    start: dt.datetime
    end: dt.datetime
    cause: str = "closed"


@dataclass
class SlotResult:
    slot_start: dt.datetime
    slot_end: dt.datetime
    result: str
    reasons: list[str] = field(default_factory=list)
    signal_state: str = SIGNAL_MISSING
    rule_id: str = ""
    rule_version: int = 1
    readiness_status: str = "UNKNOWN"


def _overlaps(a_start, a_end, b_start, b_end) -> bool:
    return a_start < b_end and b_start < a_end


def _covers(cover_start, cover_end, slot_start, slot_end) -> bool:
    """Complete coverage: the interval must span the WHOLE slot (Task 1) —
    a signal that merely overlaps the slot does not cover it."""
    return cover_start <= slot_start and slot_end <= cover_end


def _signal_state_for(
    signal: SignalSample | None, slot_start: dt.datetime, slot_end: dt.datetime, now: dt.datetime
) -> str:
    """FRESH only when the signal was issued at or before evaluation time,
    has not expired (``now >= expires_at`` → STALE, the same boundary the
    API read path uses) and its validity interval covers the COMPLETE slot;
    STALE for a cached sample that no longer covers the slot; MISSING with
    no sample at all."""
    if signal is None:
        return SIGNAL_MISSING
    if as_utc(signal.issued_at) > now:
        return SIGNAL_STALE  # issued after evaluation time — not current evidence
    if now >= as_utc(signal.expires_at):
        return SIGNAL_STALE
    if not _covers(as_utc(signal.valid_from), as_utc(signal.valid_to), slot_start, slot_end):
        return SIGNAL_STALE
    return SIGNAL_FRESH


def evaluate_slot(
    *,
    slot_start: dt.datetime,
    slot_end: dt.datetime,
    now: dt.datetime,
    readiness_status: str,
    signal: SignalSample | None,
    rule: RuleConfig,
    hard_closures: list[HardClosure] | None = None,
) -> SlotResult:
    """One slot → ELIGIBLE / INELIGIBLE / UNKNOWN with reason codes.

    Order of precedence (ENGINES §2.2, review-01 Task 1):
    1. hard closures win outright (INELIGIBLE);
    2. stale or missing REQUIRED signals can never grant work (UNKNOWN) —
       including when the rule disables freshness checking;
    3. unknown readiness can never grant work; confirmed NOT_READY and
       rule violations are INELIGIBLE;
    4. otherwise ELIGIBLE — a *candidate*, not an approval.
    """
    slot_start = as_utc(slot_start)
    slot_end = as_utc(slot_end)
    now = as_utc(now)
    state = _signal_state_for(signal, slot_start, slot_end, now)
    res = SlotResult(
        slot_start=slot_start,
        slot_end=slot_end,
        result=UNKNOWN,
        signal_state=state,
        rule_id=rule.rule_id,
        rule_version=rule.version,
        readiness_status=readiness_status,
    )

    # 1. Hard closures take precedence over everything.
    for closure in hard_closures or []:
        if _overlaps(slot_start, slot_end, as_utc(closure.start), as_utc(closure.end)):
            res.result = INELIGIBLE
            res.reasons.append(f"HARD_CLOSURE:{closure.cause}")
            return res

    # 2. Stale or missing required signals never grant eligibility — the
    # freshness flag cannot bypass this gate for a signal the rule needs.
    if rule.signal_required():
        if state == SIGNAL_MISSING:
            res.reasons.append("SIGNAL_MISSING")
            res.result = UNKNOWN
            return res
        if state == SIGNAL_STALE:
            res.reasons.append("SIGNAL_STALE")
            res.result = UNKNOWN
            return res

    # 3. Readiness: unknown never grants eligibility (either flag); a
    # confirmed NOT_READY always blocks.
    if readiness_status == "NOT_READY":
        res.result = INELIGIBLE
        res.reasons.append("CROP_NOT_READY")
        return res
    if readiness_status != "READY":
        res.result = UNKNOWN
        res.reasons.append("READINESS_UNKNOWN")
        return res

    # 4. Rule conditions on the signal value itself (only when the rule
    # actually consumes the signal and one is available).
    if rule.max_precip_probability is not None and signal is not None:
        if signal.precip_probability is None:
            res.result = UNKNOWN
            res.reasons.append("PRECIP_UNKNOWN")
            return res
        if signal.precip_probability > rule.max_precip_probability:
            res.result = INELIGIBLE
            res.reasons.append("PRECIP_ABOVE_LIMIT")
            return res
        res.reasons.append("PRECIP_WITHIN_LIMIT")

    res.result = ELIGIBLE
    if rule.signal_required():
        # Only reachable with a fresh covering signal (stale/missing
        # returned UNKNOWN above), so the state reason is accurate.
        res.reasons.insert(0, "SIGNAL_FRESH")
    else:
        res.reasons.insert(0, "SIGNAL_NOT_REQUIRED")
    if rule.requires_confirmed_readiness:
        res.reasons.append("READINESS_CONFIRMED")
    return res


def evaluate_window(
    *,
    window_start: dt.datetime,
    window_end: dt.datetime,
    slot_minutes: int = DEFAULT_SLOT_MINUTES,
    signal: SignalSample | None = None,
    signal_for_slot: Callable[[dt.datetime, dt.datetime], SignalSample | None] | None = None,
    **kwargs,
) -> list[SlotResult]:
    """Evaluate consecutive slots covering [window_start, window_end).

    The final slot is CLIPPED to the requested window end (Task 1), so no
    result ever claims a time beyond what was asked. Malformed windows
    (start not before end, non-positive slot size) and unreasonably large
    windows (more than MAX_SLOTS slots) raise :class:`WindowError`, which
    the API translates into a structured validation error.

    ``signal_for_slot`` (review-02 Task 3) lets the caller resolve a
    covering sample PER SLOT — the API passes a deterministic selector over
    stored candidates, so each slot is judged on the evidence that
    actually covers it. Without the callable, the single ``signal`` sample
    applies to every slot. The engine stays pure: the callable is injected.
    """
    window_start = as_utc(window_start)
    window_end = as_utc(window_end)
    if slot_minutes < 1:
        raise WindowError("slot_minutes must be a positive number of minutes")
    if window_start >= window_end:
        raise WindowError("window_start must precede window_end")
    step = dt.timedelta(minutes=slot_minutes)
    total_minutes = (window_end - window_start).total_seconds() / 60.0
    slot_count = int(-(-total_minutes // slot_minutes))  # ceil
    if slot_count > MAX_SLOTS:
        raise WindowError(
            f"evaluation window too large: {slot_count} slots requested, "
            f"documented limit is {MAX_SLOTS} (shorten the window or raise slot_minutes)"
        )
    results: list[SlotResult] = []
    slot = window_start
    while slot < window_end:
        slot_end = min(slot + step, window_end)  # clip the final slot
        slot_signal = signal
        if signal_for_slot is not None:
            chosen = signal_for_slot(slot, slot_end)
            # A None from the selector means "no covering sample for this
            # slot" — fall back to the ambient signal so the slot is
            # honestly classified STALE (cached data that does not cover
            # it) rather than MISSING.
            if chosen is not None:
                slot_signal = chosen
        results.append(
            evaluate_slot(slot_start=slot, slot_end=slot_end, signal=slot_signal, **kwargs)
        )
        slot = slot_end
    return results


def group_slots(results: list[SlotResult]) -> list[dict]:
    """Group adjacent slots with the same result and reasons for display
    (ENGINES §2.2 step 3) — boundaries shown are inferred candidate
    boundaries unless provenance says user-confirmed."""
    groups: list[dict] = []
    for r in results:
        same = (
            groups
            and groups[-1]["result"] == r.result
            and groups[-1]["reasons"] == r.reasons
            and groups[-1]["signal_state"] == r.signal_state
            and groups[-1]["slot_end"] == r.slot_start
        )
        if same:
            groups[-1]["slot_end"] = r.slot_end
        else:
            groups.append(
                {
                    "slot_start": r.slot_start,
                    "slot_end": r.slot_end,
                    "result": r.result,
                    "reasons": list(r.reasons),
                    "signal_state": r.signal_state,
                    "rule_id": r.rule_id,
                    "rule_version": r.rule_version,
                    "readiness_status": r.readiness_status,
                }
            )
    return [
        {
            **g,
            "slot_start": g["slot_start"].isoformat(),
            "slot_end": g["slot_end"].isoformat(),
        }
        for g in groups
    ]


def evaluate_hypothetical(
    *,
    slot_start: dt.datetime,
    slot_end: dt.datetime,
    assumed_precip_probability: float,
    assumed_readiness: str = "READY",
    rule: RuleConfig,
) -> SlotResult:
    """A manual hypothetical scenario (P03-T03): allowed with explicit
    assumptions, provenance MANUAL_ASSUMPTION, and never execution-ready —
    the result itself says so via its reasons."""
    res = SlotResult(
        slot_start=as_utc(slot_start),
        slot_end=as_utc(slot_end),
        result=UNKNOWN,
        reasons=["HYPOTHETICAL_SCENARIO", "MANUAL_ASSUMPTION"],
        signal_state=SIGNAL_MANUAL,
        rule_id=rule.rule_id,
        rule_version=rule.version,
        readiness_status=assumed_readiness,
    )
    if rule.max_precip_probability is not None:
        if assumed_precip_probability > rule.max_precip_probability:
            res.result = INELIGIBLE
            res.reasons.append("PRECIP_ABOVE_LIMIT")
            return res
        res.reasons.append("PRECIP_WITHIN_LIMIT")
    if assumed_readiness != "READY":
        res.result = UNKNOWN if assumed_readiness == "UNKNOWN" else INELIGIBLE
        res.reasons.append("ASSUMED_READINESS:" + assumed_readiness)
        return res
    res.result = ELIGIBLE
    res.reasons.append("ASSUMED_READINESS:READY")
    return res
