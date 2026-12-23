"""Injectable UTC clock.

All authorization/consent expiry checks go through clock.utcnow() so tests
(and the demo-only clock endpoint) can advance time deterministically
(P01-T04) without waiting. The override is a process-global variable: sync
handlers run in a threadpool, so a ContextVar would not survive between
requests.
"""

import datetime as dt
import threading

# Process-global override holder: sync handlers run in a threadpool, so a
# ContextVar would not survive between requests. A plain dict avoids the
# `global` statement while staying process-wide.
_state: dict[str, dt.datetime | None] = {"override": None}
_lock = threading.Lock()


def utcnow() -> dt.datetime:
    with _lock:
        value = _state["override"]
    return value if value is not None else dt.datetime.now(dt.UTC)


def set_now(value: dt.datetime | None) -> None:
    if value is not None and value.tzinfo is None:
        raise ValueError("clock override must be timezone-aware")
    with _lock:
        _state["override"] = value


def is_injected() -> bool:
    with _lock:
        return _state["override"] is not None


def clear() -> None:
    set_now(None)


def as_utc(value: dt.datetime) -> dt.datetime:
    """Normalize a datetime to aware UTC.

    SQLite does not preserve timezone info in DateTime columns; the
    application only ever writes UTC, so naive values are treated as UTC.
    Aware values in another offset are converted (review-02 Task 3), so
    equivalent instants compare equal everywhere — storage, fingerprints
    and expiry checks.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.UTC)
    return value.astimezone(dt.UTC)
