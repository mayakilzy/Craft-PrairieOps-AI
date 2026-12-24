"""Transparent predictive evaluation pipeline (ENGINES.md §2.3, P03-T04).

Pure functions: validate records, split chronologically, fit the constant
empirical-rate baseline and score the holdout with the Brier score. No
future information can leak (every issued_at must precede its event_time,
the holdout is strictly after the training window, and — review-02 Task 4 —
every training label must be observable before the earliest holdout
forecast issuance); too few samples yield INSUFFICIENT_DATA, never a fake
accuracy.

Review-01 Task 5 hard rules:
- Training and holdout records are DISJOINT and strictly chronological:
  requested counts are validated against the valid dataset size, and no
  equal-time record may straddle the train/holdout boundary (training
  labels must have been observable before the holdout starts).
- Invalid partitions raise :class:`InvalidSplit`, which run_baseline turns
  into an explicit INSUFFICIENT_DATA result — never an unhandled 500.
"""

from __future__ import annotations

import datetime as dt

from ...clock import as_utc

COMPLETED = "COMPLETED"
INSUFFICIENT_DATA = "INSUFFICIENT_DATA"

METHOD = "constant empirical train rate"
# Model identity persisted with every run so results stay interpretable
# when the baseline mechanics evolve (review-01 Task 5: model/version info).
MODEL = {"kind": "constant_empirical_rate", "version": 1}
# A constant-rate baseline needs at least two training labels and one
# holdout label to mean anything; below that the run is INSUFFICIENT_DATA.
MIN_TRAIN = 2
MIN_TEST = 1

DEFAULT_LIMITATIONS = (
    "Synthetic fixture evaluation demonstrates the correctness of the "
    "evaluation pipeline (chronological split, no future leakage, Brier "
    "scoring), not proven agronomic accuracy in Saskatchewan. The constant "
    "train-rate baseline is transparent by construction; a richer model "
    "would have to beat it on a held-out set before being considered."
)


class InvalidSplit(ValueError):
    """The requested chronological partition is impossible (Task 5).

    Raised for non-negative violations: counts summing beyond the dataset,
    or an equal-time record straddling the train/holdout boundary. The API
    surfaces this as an explicit INSUFFICIENT_DATA result with the reason —
    never an unhandled HTTP 500.
    """


def _parse_ts(value: object) -> dt.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return as_utc(parsed)


def validate_records(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """(valid, rejected) — a record needs a 0/1 label, an event_time and an
    issued_at that does NOT postdate the event (no future leakage)."""
    valid: list[dict] = []
    rejected: list[dict] = []
    for i, rec in enumerate(records):
        if not isinstance(rec, dict):
            rejected.append({"index": i, "reason": "record must be an object"})
            continue
        label = rec.get("label")
        if label not in (0, 1):
            rejected.append({"index": i, "reason": "label must be 0 or 1"})
            continue
        event_time = _parse_ts(rec.get("event_time"))
        issued_at = _parse_ts(rec.get("issued_at"))
        if event_time is None or issued_at is None:
            rejected.append({"index": i, "reason": "event_time and issued_at required (ISO UTC)"})
            continue
        if issued_at > event_time:
            # The forecast must be issued BEFORE the event it predicts.
            rejected.append({"index": i, "reason": "future_leakage: issued_at after event_time"})
            continue
        valid.append(
            {
                "label": int(label),
                "event_time": event_time,
                "issued_at": issued_at,
            }
        )
    return valid, rejected


def _default_counts(total: int) -> tuple[int, int]:
    # First two thirds train, last third holdout (at least the minimums
    # when the data allows).
    train = max(MIN_TRAIN, (total * 2) // 3)
    return train, total - train


def chronological_split(
    records: list[dict], train_count: int | None = None, test_count: int | None = None
) -> tuple[list[dict], list[dict]]:
    """Sort by event_time, then take the FIRST n as training and the LAST m
    as holdout. The two sets are disjoint and strictly chronological:

    - explicit counts are validated: non-negative, summing to at most the
      dataset, never leaving an equal-time record on both sides of the
      boundary (``max(train event_time) < min(test event_time)``), AND
      never violating the forecast cutoff (review-02 Task 4):
      ``max(train event_time) < min(test issued_at)`` — every training
      label must have been observable before the earliest holdout forecast
      was issued, otherwise the backtest silently uses labels the forecast
      could not have had. Violations raise :class:`InvalidSplit`;
    - default counts (None) absorb boundary holdout records into the
      training set until the split is strictly chronological and
      leakage-free, so a default run never permits either failure mode
      silently; if the data cannot support a leakage-free default split,
      that is reported as an InvalidSplit too (surfaced as a structured
      INSUFFICIENT_DATA result by run_baseline).
    """
    ordered = sorted(records, key=lambda r: (r["event_time"], r["issued_at"]))
    total = len(ordered)
    default_mode = train_count is None and test_count is None
    if default_mode:
        train_count, test_count = _default_counts(total)
    elif train_count is None:
        train_count = total - test_count
    elif test_count is None:
        test_count = total - train_count
    if not isinstance(train_count, int) or not isinstance(test_count, int):
        raise InvalidSplit("train_count and test_count must be integers")
    if train_count < 0 or test_count < 0:
        raise InvalidSplit("train_count and test_count must be non-negative")
    if train_count + test_count > total:
        raise InvalidSplit(
            f"requested partition ({train_count} train + {test_count} test) exceeds the "
            f"{total} valid records — training and holdout must be disjoint"
        )
    train = ordered[:train_count]
    test = ordered[total - test_count :] if test_count > 0 else []

    # Strict chronology AND label availability: no equal-time record may
    # straddle the boundary, and training labels must exist before the
    # earliest holdout forecast issuance (conservative cutoff: strictly
    # before, equality included in the violation).
    absorbed_leakage = False
    while train and test:
        violation = _boundary_violation(train, test)
        if violation is None:
            break
        if default_mode:
            # default mode: absorb the boundary record into training
            train.append(test.pop(0))
            absorbed_leakage = True
            continue
        raise InvalidSplit(violation)
    if absorbed_leakage and not test:
        raise InvalidSplit(
            "the default partition cannot avoid training-label/holdout-issuance "
            "leakage with this data; pass explicit counts that split before the "
            "earliest holdout issuance or add earlier records"
        )
    return train, test


def _ts(value) -> dt.datetime:
    """Coerce a stored or raw record timestamp (validated records carry
    datetimes; direct chronological_split callers may pass ISO strings)."""
    if isinstance(value, dt.datetime):
        return as_utc(value)
    parsed = _parse_ts(value)
    if parsed is None:
        raise InvalidSplit(f"unparseable timestamp: {value!r}")
    return parsed


def _boundary_violation(train: list[dict], test: list[dict]) -> str | None:
    """Why this train/holdout boundary is not a valid forecast backtest:
    equal event times straddling it, or training labels that only became
    observable at or after the earliest holdout forecast issuance."""
    train_max = max(_ts(r["event_time"]) for r in train)
    if _ts(test[0]["event_time"]) <= train_max:
        return (
            "equal-time records would straddle the train/holdout boundary "
            "(training labels must exist before the holdout starts); choose counts "
            "that split on distinct event times"
        )
    earliest_holdout_issued = min(_ts(r["issued_at"]) for r in test)
    if earliest_holdout_issued <= train_max:
        return (
            "training labels would not have been available before the earliest "
            f"holdout forecast was issued (latest training event {train_max.isoformat()} "
            f"is not before earliest holdout issuance {earliest_holdout_issued.isoformat()}); "
            "a leakage-free forecast backtest needs an earlier split point"
        )
    return None


def brier_score(probabilities: list[float], labels: list[int]) -> float:
    """Mean((p - y)^2) over the holdout (ENGINES §2.3)."""
    if not labels:
        raise ValueError("brier score needs at least one holdout label")
    return sum((p - y) ** 2 for p, y in zip(probabilities, labels, strict=True)) / len(labels)


def _split_bounds(train: list[dict], test: list[dict]) -> dict:
    return {
        "train_from": train[0]["event_time"].isoformat() if train else None,
        "train_until": train[-1]["event_time"].isoformat() if train else None,
        "holdout_from": test[0]["event_time"].isoformat() if test else None,
        "holdout_until": test[-1]["event_time"].isoformat() if test else None,
        # Review-02 Task 4: the enforced forecast cutoff, for the record.
        "label_cutoff": train[-1]["event_time"].isoformat() if train else None,
        "earliest_holdout_issued_at": min(r["issued_at"] for r in test).isoformat()
        if test
        else None,
        "train_event_times": [r["event_time"].isoformat() for r in train],
        "test_event_times": [r["event_time"].isoformat() for r in test],
        "disjoint": True,
        "leakage_free": True,
    }


def run_baseline(
    records: list[dict],
    *,
    train_count: int | None = None,
    test_count: int | None = None,
    source_label: str = "inline records",
) -> dict:
    """Validate → chronological split → constant-rate baseline → metrics.

    Returns train_rate, brier, counts, coverage, model identity, split
    boundaries, lineage inputs and status. All values are computed from the
    records; nothing is hardcoded. An impossible partition becomes an
    explicit INSUFFICIENT_DATA result with the reason (never an exception
    escaping to a 500)."""
    valid, rejected = validate_records(records)
    coverage_pct = round(100.0 * len(valid) / len(records), 2) if records else 0.0

    out: dict = {
        "method": METHOD,
        "model": dict(MODEL),
        "status": INSUFFICIENT_DATA,
        "train_count": 0,
        "test_count": 0,
        "total_records": len(records),
        "valid_records": len(valid),
        "rejected_records": rejected,
        "coverage_pct": coverage_pct,
        "train_rate": None,
        "brier": None,
        "predictions": [],
        "source": source_label,
        "limitations": DEFAULT_LIMITATIONS,
        "split": {"requested_train_count": train_count, "requested_test_count": test_count},
    }
    try:
        train, test = chronological_split(valid, train_count, test_count)
    except InvalidSplit as exc:
        out["invalid_split"] = True
        out["insufficient_reason"] = f"invalid_split: {exc}"
        return out

    out["train_count"] = len(train)
    out["test_count"] = len(test)
    out["split"] = _split_bounds(train, test) | {
        "requested_train_count": train_count,
        "requested_test_count": test_count,
    }
    if len(train) < MIN_TRAIN or len(test) < MIN_TEST:
        out["insufficient_reason"] = (
            f"needs at least {MIN_TRAIN} training and {MIN_TEST} holdout labels; "
            f"got {len(train)}/{len(test)}"
        )
        return out

    # No future leakage: every holdout event is strictly after training —
    # guaranteed by chronological_split (equal-time straddling is rejected).
    rate = sum(r["label"] for r in train) / len(train)
    probabilities = [rate] * len(test)
    labels = [r["label"] for r in test]
    brier = brier_score(probabilities, labels)

    out.update(
        {
            "status": COMPLETED,
            "train_rate": round(rate, 4),
            "brier": round(brier, 4),
            "predictions": [
                {
                    "event_time": r["event_time"].isoformat(),
                    "issued_at": r["issued_at"].isoformat(),
                    "probability": round(rate, 4),
                    "label": r["label"],
                }
                for r in test
            ],
        }
    )
    return out
