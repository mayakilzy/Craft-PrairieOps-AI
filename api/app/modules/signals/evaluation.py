"""Transparent predictive evaluation pipeline (ENGINES.md §2.3, P03-T04).

Pure functions: validate records, split chronologically, fit the constant
empirical-rate baseline and score the holdout with the Brier score. No
future information can leak (every issued_at must precede its event_time,
and the holdout is strictly after the training window); too few samples
yield INSUFFICIENT_DATA, never a fake accuracy.
"""

from __future__ import annotations

import datetime as dt

from ...clock import as_utc

COMPLETED = "COMPLETED"
INSUFFICIENT_DATA = "INSUFFICIENT_DATA"

METHOD = "constant empirical train rate"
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


def chronological_split(
    records: list[dict], train_count: int | None = None, test_count: int | None = None
) -> tuple[list[dict], list[dict]]:
    """Sort by event_time, then take the FIRST n as training and the LAST m
    as holdout — the holdout is strictly later in time than training."""
    ordered = sorted(records, key=lambda r: (r["event_time"], r["issued_at"]))
    if train_count is None or test_count is None:
        # Default: first two thirds train, last third holdout (at least the
        # minimums when the data allows).
        total = len(ordered)
        default_train = max(MIN_TRAIN, (total * 2) // 3)
        train_count = train_count if train_count is not None else default_train
        test_count = test_count if test_count is not None else total - train_count
    train = ordered[:train_count]
    test = ordered[len(ordered) - test_count :] if test_count > 0 else []
    return train, test


def brier_score(probabilities: list[float], labels: list[int]) -> float:
    """Mean((p - y)^2) over the holdout (ENGINES §2.3)."""
    if not labels:
        raise ValueError("brier score needs at least one holdout label")
    return sum((p - y) ** 2 for p, y in zip(probabilities, labels, strict=True)) / len(labels)


def run_baseline(
    records: list[dict],
    *,
    train_count: int | None = None,
    test_count: int | None = None,
    source_label: str = "inline records",
) -> dict:
    """Validate → chronological split → constant-rate baseline → metrics.

    Returns train_rate, brier, counts, coverage, split bounds, status.
    All values are computed from the records; nothing is hardcoded."""
    valid, rejected = validate_records(records)
    coverage_pct = round(100.0 * len(valid) / len(records), 2) if records else 0.0
    train, test = chronological_split(valid, train_count, test_count)

    out: dict = {
        "method": METHOD,
        "status": INSUFFICIENT_DATA,
        "train_count": len(train),
        "test_count": len(test),
        "total_records": len(records),
        "valid_records": len(valid),
        "rejected_records": rejected,
        "coverage_pct": coverage_pct,
        "train_rate": None,
        "brier": None,
        "predictions": [],
        "source": source_label,
        "limitations": DEFAULT_LIMITATIONS,
        "split": {
            "train_event_times": [r["event_time"].isoformat() for r in train],
            "test_event_times": [r["event_time"].isoformat() for r in test],
        },
    }
    if len(train) < MIN_TRAIN or len(test) < MIN_TEST:
        out["insufficient_reason"] = (
            f"needs at least {MIN_TRAIN} training and {MIN_TEST} holdout labels; "
            f"got {len(train)}/{len(test)}"
        )
        return out

    # No future leakage: every holdout event is strictly after training.
    max_train_time = max(r["event_time"] for r in train)
    min_test_time = min(r["event_time"] for r in test)
    if min_test_time < max_train_time:
        raise ValueError("holdout overlaps training window — chronological split violated")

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
