"""Weather source adapters (ENGINES.md §2.1, P03-T02/T06).

Three explicit modes, never a silent fallback between them:
- SYNTHETIC: deterministic fixture data ("AgentCraft synthetic demo").
- PUBLIC: the documented public connector. The candidate live source is
  ECCC MSC GeoMet (specs/DATA_GOVERNANCE.md §1); live network access is
  not used in the offline demo, so the practical authorized path is the
  validated manual public ingest (CSV with provenance) — and until data
  is ingested the mode honestly reports NO_DATA.
- UNAVAILABLE: the source is down; the last cached sample is reported
  with a stale warning, never replaced by synthetic data.

The clock is injected (clock.utcnow) so tests and the demo clock endpoint
make retrieval, freshness and expiry deterministic.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from ...clock import as_utc, utcnow
from ...paths import repo_root

SYNTHETIC = "SYNTHETIC"
PUBLIC = "PUBLIC"
UNAVAILABLE = "UNAVAILABLE"

OK = "OK"
ERROR = "ERROR"
NO_DATA = "NO_DATA"
STATE_UNAVAILABLE = "UNAVAILABLE"

SYNTHETIC_SOURCE = "AgentCraft synthetic demo"
PUBLIC_CANDIDATE = (
    "ECCC MSC GeoMet (documented candidate; offline demo uses validated manual ingest)"
)


@dataclass
class AdapterSample:
    """One normalized sample the adapter produced (ENGINES §2.1)."""

    variable: str
    value: float
    unit: str
    forecast: bool
    issued_at: dt.datetime
    valid_from: dt.datetime
    valid_to: dt.datetime
    expires_at: dt.datetime
    source: str
    quality: str = "OK"
    coverage: str = "farm locality"
    origin: str = SYNTHETIC


@dataclass
class RetrievalResult:
    """Retrieval outcome with explicit state — errors are data, not
    exceptions, and the caller attaches them to the source state."""

    mode: str
    state: str
    ok: bool
    samples: list[AdapterSample] = field(default_factory=list)
    error: str | None = None


def _hour_floor(now: dt.datetime) -> dt.datetime:
    return now.replace(minute=0, second=0, microsecond=0)


class SyntheticAdapter:
    """Deterministic synthetic weather generator: values are fixed fixture
    constants (matching signals_case.json's fresh signal), timestamps are
    derived from the injected clock."""

    mode = SYNTHETIC
    # Fixture constants (signals_case.json fresh_signal): precip 0.20
    # fraction, issued on the hour, valid one hour, expiring three hours
    # after issue. The temperature is an additional labeled demo value.
    VALUES = {
        "precip_probability": (0.20, "fraction"),
        "air_temperature": (18.5, "celsius"),
    }

    def describe(self) -> dict:
        return {
            "mode": SYNTHETIC,
            "source": SYNTHETIC_SOURCE,
            "documented": "deterministic fixture values, injected clock",
        }

    def fetch(self, now: dt.datetime | None = None) -> RetrievalResult:
        # Timing mirrors signals_case.json's fresh signal: issued one hour
        # before the current hour, valid through that hour, expiring two
        # hours later (issued + 3h).
        now = as_utc(now or utcnow())
        valid_from = _hour_floor(now)
        issued = valid_from - dt.timedelta(hours=1)
        valid_to = valid_from + dt.timedelta(hours=1)
        expires = valid_from + dt.timedelta(hours=2)
        samples = [
            AdapterSample(
                variable=variable,
                value=value,
                unit=unit,
                forecast=True,
                issued_at=issued,
                valid_from=valid_from,
                valid_to=valid_to,
                expires_at=expires,
                source=SYNTHETIC_SOURCE,
            )
            for variable, (value, unit) in self.VALUES.items()
        ]
        return RetrievalResult(mode=SYNTHETIC, state=OK, ok=True, samples=samples)


class PublicAdapter:
    """The documented public connector (P03-T06).

    Live network retrieval is intentionally NOT implemented in the offline
    demo (the candidate ECCC MSC GeoMet endpoint would need verified
    access — DATA_GOVERNANCE §1). Authorized practical ingest is the
    manual public upload with provenance; this adapter fetch() therefore
    reports NO_DATA honestly: it never falls back to synthetic data and
    never presents a fixture as live."""

    mode = PUBLIC

    def __init__(self, enabled: bool = False):
        self.enabled = enabled

    def describe(self) -> dict:
        return {
            "mode": PUBLIC,
            "enabled": self.enabled,
            "candidate_source": PUBLIC_CANDIDATE,
            "offline_path": "validated manual public ingest (CSV/JSON with provenance)",
        }

    def fetch(self, now: dt.datetime | None = None) -> RetrievalResult:
        if not self.enabled:
            return RetrievalResult(
                mode=PUBLIC,
                state=ERROR,
                ok=False,
                error="public adapter disabled: no live connector is configured in this "
                "environment; use the documented manual public ingest (offline) or "
                "enable the adapter with verified access.",
            )
        return RetrievalResult(
            mode=PUBLIC,
            state=NO_DATA,
            ok=False,
            error="public connector enabled but no live fetch is implemented in the "
            "offline demo; ingest public data manually with provenance.",
        )


class UnavailableAdapter:
    """Explicit down mode: no data, last cached sample stays stale."""

    mode = UNAVAILABLE

    def describe(self) -> dict:
        return {"mode": UNAVAILABLE, "documented": "source down; cached data stays stale"}

    def fetch(self, now: dt.datetime | None = None) -> RetrievalResult:
        return RetrievalResult(
            mode=UNAVAILABLE,
            state=STATE_UNAVAILABLE,
            ok=False,
            error="weather source unavailable; no data retrieved and no synthetic "
            "substitution is performed.",
        )


def adapter_for(mode: str, public_enabled: bool = False):
    if mode == SYNTHETIC:
        return SyntheticAdapter()
    if mode == PUBLIC:
        return PublicAdapter(enabled=public_enabled)
    if mode == UNAVAILABLE:
        return UnavailableAdapter()
    raise ValueError(f"unknown signals mode '{mode}' (SYNTHETIC | PUBLIC | UNAVAILABLE)")


def load_baseline_fixture() -> tuple[list[dict], dict]:
    """The labeled records for the exact toy evaluation (signals_case.json
    baseline_evaluation) plus the fixture metadata for lineage."""
    import json

    path = repo_root() / "master-plan" / "fixtures" / "signals_case.json"
    data = json.loads(path.read_text())
    ev = data["baseline_evaluation"]
    records = [
        {"event_time": r["event_time"], "issued_at": r["issued_at"], "label": r["label"]}
        for r in ev["records"]
    ]
    return records, {
        "fixture": "master-plan/fixtures/signals_case.json",
        "origin": data.get("origin", "SYNTHETIC"),
        "disclaimer": data.get("disclaimer", ""),
        "train_first_n": ev.get("train_first_n"),
        "test_last_n": ev.get("test_last_n"),
        "expected": ev.get("expected", {}),
    }
