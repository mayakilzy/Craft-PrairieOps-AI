"""Effective work-window eligibility (review-02 Task 3).

The single check every read path — and the P04 planner — consults instead
of trusting the stored ``execution_ready`` boolean alone. A window is
operationally execution-ready only when ALL of the following hold:

- provenance USER_CONFIRMED with result ELIGIBLE and the stored flag set
  (forecast candidates and hypothetical scenarios are never
  execution-ready);
- the confirmation provenance is COMPLETE: confirming user, confirmation
  time and the source assessment id. Rows written by the pre-review-01
  confirm endpoint (schema ``p03_0006``, before migration ``p03_0007``
  added the metadata) set the flag without this provenance; they stay
  readable historical records but are never authoritative;
- the row is neither stale (inputs changed or the window was superseded)
  nor time-expired (slot end at or before now);
- the window's signal basis is compatible with the CONFIGURED source
  mode: a synthetic-derived window never grants public operational
  readiness and vice versa; the UNAVAILABLE mode grants nothing (its
  cached rows remain visible for honest reporting but are not current
  operational evidence). Windows that rest on no signal at all
  (readiness-only rules, ``signal_id`` NULL) are mode-independent, while
  a signal-DEPENDENT row whose referenced signal origin could not be
  resolved (e.g. the signal row is gone) fails CLOSED — unresolved
  provenance is never treated as signal independence (pre-merge
  maintenance case 2).

The check is pure: the caller passes the row's signal origin (resolved
from ``signal_id`` by the API layer) and the configured mode. Rows
without a ``signal_id`` attribute are treated as signal-less.
"""

from __future__ import annotations

import datetime as dt

from ...clock import as_utc
from .adapters import PUBLIC, SYNTHETIC
from .engine import ELIGIBLE, USER_CONFIRMED

# Which signal origin each mode serves operationally; UNAVAILABLE serves
# none — the source is down and cached rows are not current evidence.
MODE_SERVED_ORIGIN: dict[str, str | None] = {
    SYNTHETIC: SYNTHETIC,
    PUBLIC: "PUBLIC",
}


def confirmation_provenance_complete(row) -> bool:
    """Legacy guard (review-02 Task 2): a user-confirmed window must carry
    the confirming user, confirmation time and source assessment id."""
    return bool(row.confirmed_by_user_id and row.confirmed_at and row.confirmed_from_assessment_id)


def row_references_signal(row) -> bool:
    """Whether the assessment actually rests on a stored signal row.
    ``signal_id`` NULL means a genuinely signal-independent, readiness-only
    window; a set ``signal_id`` means the window is signal-dependent and
    its origin MUST be resolvable (rows lacking the attribute, e.g. test
    stubs, are treated as signal-less)."""
    return bool(getattr(row, "signal_id", None))


def signal_origin_compatible(mode: str, signal_origin: str | None) -> bool:
    """Mode compatibility of the window's signal basis. A signal-less
    window (readiness-only rule) does not rest on any source."""
    if signal_origin is None:
        return True
    served = MODE_SERVED_ORIGIN.get(mode)
    return served is not None and signal_origin == served


def effective_window_eligibility(
    row,
    *,
    now: dt.datetime,
    mode: str,
    signal_origin: str | None = None,
) -> dict:
    """One reusable verdict for read paths and the P04 planner.

    Returns ``{"execution_ready": bool, "expired": bool, "reasons":
    [...]}`` — reasons name every gate that blocks operational readiness,
    so callers (API, UI, planner) can explain exactly why a stored
    confirmed window is not execution-ready right now.
    """
    reasons: list[str] = []
    expired = as_utc(row.slot_end_at) <= as_utc(now)
    if row.provenance != USER_CONFIRMED:
        reasons.append(f"provenance:{row.provenance}")
    if row.result != ELIGIBLE:
        reasons.append(f"result:{row.result}")
    if not row.execution_ready:
        reasons.append("execution_ready_flag_not_set")
    if row.provenance == USER_CONFIRMED and not confirmation_provenance_complete(row):
        reasons.append("incomplete_confirmation_provenance")
    if row.stale:
        reasons.append(f"stale:{row.stale_reason or 'unknown'}")
    if expired:
        reasons.append("expired")
    if row_references_signal(row) and signal_origin is None:
        # Signal-dependent row whose origin could not be resolved: fail
        # closed — this is NOT signal independence.
        reasons.append("signal_origin_unresolved")
    elif not signal_origin_compatible(mode, signal_origin):
        reasons.append(f"signal_origin_incompatible_with_mode:{mode}")
    return {"execution_ready": not reasons, "expired": expired, "reasons": reasons}
