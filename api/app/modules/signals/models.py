"""P03 signal entities: weather signals, operation rules, work windows,
source state and baseline evaluations (CONTRACTS.md §2, ENGINES.md §2).

Every row is org-scoped, provenance-bearing (origin, source, demo flag)
and honest about retrieval state — a missing public source is recorded as
missing, never silently replaced by synthetic data.
"""

import datetime as dt

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base, TimestampMixin


class WeatherSignal(TimestampMixin, Base):
    """One normalized weather variable for one org and validity interval
    (ENGINES.md §2.1): source, issued/valid/expires timestamps, forecast
    vs observed, value + unit, quality and provenance."""

    __tablename__ = "weather_signals"
    __table_args__ = (Index("ix_weather_signals_org_issued", "org_id", "issued_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    variable: Mapped[str] = mapped_column(String(32))  # e.g. precip_probability
    value: Mapped[float] = mapped_column(Numeric(8, 4))
    unit: Mapped[str] = mapped_column(String(16))  # fraction | mm | celsius
    forecast: Mapped[bool] = mapped_column(Boolean, default=True)
    issued_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    valid_from: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(64))  # provenance label
    quality: Mapped[str] = mapped_column(String(16), default="OK")
    coverage: Mapped[str] = mapped_column(String(200), default="farm locality")
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class OperationRule(TimestampMixin, Base):
    """Versioned, configurable operation rule (ENGINES.md §2.2).

    Rule thresholds are provided by an authorized user or cited source and
    carry a validation status — demo fixtures use visibly labeled
    illustrative assumptions, never invented universal agronomy.
    """

    __tablename__ = "operation_rules"
    __table_args__ = (
        Index("ix_operation_rules_org_rid_ver", "org_id", "rule_id", "version", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    rule_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    operation: Mapped[str] = mapped_column(String(32), default="HARVEST")
    crop_codes_json: Mapped[str] = mapped_column(Text, default='["*"]')
    requires_confirmed_readiness: Mapped[bool] = mapped_column(Boolean, default=True)
    conditions_json: Mapped[str] = mapped_column(Text, default="{}")
    validation_status: Mapped[str] = mapped_column(String(24), default="ILLUSTRATIVE_DEMO")
    limitations: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("app_users.id"))
    origin: Mapped[str] = mapped_column(String(16), default="DERIVED")
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class WorkWindowAssessment(TimestampMixin, Base):
    """One evaluated slot with result, reasons, provenance and versioning
    (ENGINES.md §2.2 algorithm). Previous results are preserved and marked
    stale when their inputs change — never silently mutated."""

    __tablename__ = "work_window_assessments"
    __table_args__ = (Index("ix_work_windows_org_field", "org_id", "field_id", "slot_start_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    field_id: Mapped[str] = mapped_column(ForeignKey("fields.id"), index=True)
    rule_id: Mapped[str] = mapped_column(String(64))
    rule_version: Mapped[int] = mapped_column(Integer)
    slot_start_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    slot_end_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    result: Mapped[str] = mapped_column(String(16))  # ELIGIBLE | INELIGIBLE | UNKNOWN
    reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    provenance: Mapped[str] = mapped_column(
        String(24)
    )  # FORECAST_CANDIDATE|USER_CONFIRMED|HYPOTHETICAL
    signal_id: Mapped[str | None] = mapped_column(ForeignKey("weather_signals.id"))
    signal_state: Mapped[str] = mapped_column(String(16))  # FRESH|STALE|MISSING|MANUAL_ASSUMPTION
    readiness_status: Mapped[str] = mapped_column(String(16))  # snapshot used
    hard_closures_json: Mapped[str] = mapped_column(Text, default="[]")
    assumed_inputs_json: Mapped[str] = mapped_column(Text, default="{}")
    execution_ready: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    stale: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    stale_reason: Mapped[str | None] = mapped_column(String(64))
    # Review-01 Task 2: confirmation is an explicit, attributable act on a
    # specific assessment — the confirming user, time and origin assessment
    # are recorded (nullable: forecast candidates are unconfirmed).
    confirmed_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("app_users.id"))
    confirmed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_from_assessment_id: Mapped[str | None] = mapped_column(String(36))
    origin: Mapped[str] = mapped_column(String(16), default="DERIVED")
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class SignalSourceState(TimestampMixin, Base):
    """Retrieval state for the org's active source mode: last attempt,
    last success, last error and the cached last-valid signal (ENGINES
    §2.1 cache-with-status). One row per org (the active mode)."""

    __tablename__ = "signal_source_state"
    __table_args__ = (Index("ix_signal_source_state_org", "org_id", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    mode: Mapped[str] = mapped_column(String(16))  # SYNTHETIC | PUBLIC | UNAVAILABLE
    state: Mapped[str] = mapped_column(String(16))  # OK | ERROR | UNAVAILABLE | NO_DATA
    last_attempt_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    cached_signal_id: Mapped[str | None] = mapped_column(ForeignKey("weather_signals.id"))
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class BaselineEvaluation(TimestampMixin, Base):
    """Persisted transparent predictive evaluation run (ENGINES.md §2.3):
    method, chronological split, rate/Brier/counts/coverage, data lineage
    and limitations. INSUFFICIENT_DATA when samples are too few."""

    __tablename__ = "baseline_evaluations"
    __table_args__ = (Index("ix_baseline_evals_org_version", "org_id", "version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    method: Mapped[str] = mapped_column(String(64), default="constant empirical train rate")
    status: Mapped[str] = mapped_column(String(16))  # COMPLETED | INSUFFICIENT_DATA
    train_count: Mapped[int] = mapped_column(Integer, default=0)
    test_count: Mapped[int] = mapped_column(Integer, default=0)
    train_rate: Mapped[float | None] = mapped_column(Numeric(8, 4))
    brier: Mapped[float | None] = mapped_column(Numeric(8, 4))
    coverage_pct: Mapped[float | None] = mapped_column(Numeric(5, 2))
    lineage_json: Mapped[str] = mapped_column(Text, default="{}")
    split_json: Mapped[str] = mapped_column(Text, default="{}")
    limitations: Mapped[str] = mapped_column(Text, default="")
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("app_users.id"))
    origin: Mapped[str] = mapped_column(String(16), default="DERIVED")
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
