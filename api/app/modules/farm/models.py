"""Farm module — the P02 digital twin domain (specs/CONTRACTS.md §2).

P00/P01 stored seeded seasons, fields and GeoJSON geometry text; P02 adds the
full twin: farm profile, org-scoped seasons with crop windows, field geometry
validation with computed acreage and discrepancy review, crop readiness
records, machines, operators, availability intervals, storage/transport,
work tasks, and transactional domain change events for the later planner
(P04). Units are explicit everywhere; timestamps are stored UTC and
displayed locally via the farm's IANA timezone.
"""

import datetime as dt

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base, TimestampMixin

AREA = Numeric(10, 2)  # acres, two decimals (CONTRACTS §1 canonical storage)


class FarmProfile(TimestampMixin, Base):
    """Farm-level setup: region, IANA timezone and unit preference (FARM-01)."""

    __tablename__ = "farm_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), unique=True, index=True)
    region_id: Mapped[str | None] = mapped_column(String(64))
    timezone: Mapped[str | None] = mapped_column(String(64))  # IANA, e.g. America/Regina
    area_unit: Mapped[str] = mapped_column(String(8), default="ac")
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    # True when this row was created by a demo-mode workflow (reset safety:
    # DERIVED + demo rows belong to the disposable demo environment).
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Season(TimestampMixin, Base):
    """Crop season. Seeded demo seasons are shared (org_id NULL); seasons an
    organization creates through the API are org-scoped (CONTRACTS §2)."""

    __tablename__ = "seasons"
    # Organization-scoped reference uniqueness (review-02 Task 3),
    # matching the p02_0005 composite index in the actual database.
    __table_args__ = (Index("ix_seasons_org_ref", "org_id", "ref", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ref: Mapped[str] = mapped_column(String(64))
    year: Mapped[int] = mapped_column(Integer)
    region_id: Mapped[str | None] = mapped_column(String(64))
    timezone: Mapped[str | None] = mapped_column(String(64))
    org_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id"), index=True)
    # Crop season window (UTC storage, local display).
    start_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    # True when this row was created by a demo-mode workflow (reset safety:
    # DERIVED + demo rows belong to the disposable demo environment).
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Field(TimestampMixin, Base):
    __tablename__ = "fields"
    # Organization-scoped reference uniqueness (review-02 Task 3),
    # matching the p02_0005 composite index in the actual database.
    __table_args__ = (Index("ix_fields_org_ref", "owner_org_id", "ref", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ref: Mapped[str] = mapped_column(String(64))
    owner_org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    season_id: Mapped[str] = mapped_column(ForeignKey("seasons.id"))
    name: Mapped[str] = mapped_column(String(200))
    crop_code: Mapped[str] = mapped_column(String(64))
    declared_area_ac: Mapped[float] = mapped_column(AREA)
    area_source: Mapped[str] = mapped_column(String(32), default="DECLARED")
    # P02: geometry-derived acreage kept SEPARATE from the declared value
    # (ENGINES §1); comparison status WITHIN_TOLERANCE / REVIEW_REQUIRED /
    # DECLARED_ONLY when no geometry was validated yet.
    computed_area_ac: Mapped[float | None] = mapped_column(AREA, nullable=True)
    area_comparison: Mapped[str] = mapped_column(String(32), default="DECLARED_ONLY")
    state: Mapped[str] = mapped_column(String(16), default="ACTIVE")
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # GeoJSON (SRID 4326) stored as text; validated by the geo engine.
    geometry_json: Mapped[str] = mapped_column(Text)
    region_id: Mapped[str | None] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    # True when this row was created by a demo-mode workflow (reset safety:
    # DERIVED + demo rows belong to the disposable demo environment).
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(200))


class CropReadiness(TimestampMixin, Base):
    """Human-confirmed or rule-validated readiness — never assumed (CONTRACTS §2)."""

    __tablename__ = "crop_readiness"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    field_id: Mapped[str] = mapped_column(ForeignKey("fields.id"), index=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    status: Mapped[str] = mapped_column(String(16))  # READY | NOT_READY | UNKNOWN
    observed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    moisture_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)
    confirmed_by_user_id: Mapped[str] = mapped_column(ForeignKey("app_users.id"))
    source: Mapped[str] = mapped_column(String(32), default="USER_CONFIRMED")
    origin: Mapped[str] = mapped_column(String(16), default="DERIVED")
    # True when this row was created by a demo-mode workflow (reset safety:
    # DERIVED + demo rows belong to the disposable demo environment).
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Machine(TimestampMixin, Base):
    """Machinery with capability and productivity rate; units explicit (FARM-03)."""

    __tablename__ = "machines"
    # Organization-scoped reference uniqueness (review-02 Task 3),
    # matching the p02_0005 composite index in the actual database.
    __table_args__ = (Index("ix_machines_org_ref", "org_id", "ref", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    ref: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    equipment_type: Mapped[str] = mapped_column(String(64))
    capabilities_json: Mapped[str] = mapped_column(Text)  # JSON list, e.g. ["HARVEST"]
    rate_ac_per_h: Mapped[float] = mapped_column(AREA)
    rate_unit: Mapped[str] = mapped_column(String(16), default="ac/h")
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE")
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    # True when this row was created by a demo-mode workflow (reset safety:
    # DERIVED + demo rows belong to the disposable demo environment).
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(200))


class OperatorResource(TimestampMixin, Base):
    """Operator as a work resource (capabilities, explicit hours limit) —
    personal data is minimized: a display name and scheduling facts only."""

    __tablename__ = "operator_resources"
    # Organization-scoped reference uniqueness (review-02 Task 3),
    # matching the p02_0005 composite index in the actual database.
    __table_args__ = (Index("ix_operator_resources_org_ref", "org_id", "ref", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    ref: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    capabilities_json: Mapped[str] = mapped_column(Text)
    max_scheduled_hours: Mapped[float] = mapped_column(Numeric(6, 2))
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE")
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    # True when this row was created by a demo-mode workflow (reset safety:
    # DERIVED + demo rows belong to the disposable demo environment).
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(200))


class ResourceAvailability(TimestampMixin, Base):
    """Explicit availability interval for a machine or operator resource.
    Intervals are nonnegative; overlapping intervals for the same resource
    are rejected and reconciled explicitly by the caller (CONTRACTS §2)."""

    __tablename__ = "resource_availabilities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    resource_type: Mapped[str] = mapped_column(String(16))  # MACHINE | OPERATOR
    resource_ref: Mapped[str] = mapped_column(String(64))
    start_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="AVAILABLE")
    cause: Mapped[str | None] = mapped_column(String(200))
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="USER_ENTERED")
    origin: Mapped[str] = mapped_column(String(16), default="DERIVED")
    # True when this row was created by a demo-mode workflow (reset safety:
    # DERIVED + demo rows belong to the disposable demo environment).
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class StorageTransport(TimestampMixin, Base):
    """Storage/transport constraint (tonnes); plans must not exceed capacity."""

    __tablename__ = "storage_transport"
    # Organization-scoped reference uniqueness (review-02 Task 3),
    # matching the p02_0005 composite index in the actual database.
    __table_args__ = (Index("ix_storage_transport_org_ref", "org_id", "ref", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    ref: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))  # STORAGE | TRANSPORT
    name: Mapped[str] = mapped_column(String(200))
    capacity_tonnes: Mapped[float] = mapped_column(Numeric(10, 2))
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE")
    assumptions: Mapped[str | None] = mapped_column(Text)
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    # True when this row was created by a demo-mode workflow (reset safety:
    # DERIVED + demo rows belong to the disposable demo environment).
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(200))


class WorkTask(TimestampMixin, Base):
    """Field work with explicit windows and completion state; negative area
    and over-completion are rejected by the API (CONTRACTS §2)."""

    __tablename__ = "work_tasks"
    # Organization-scoped reference uniqueness (review-02 Task 3),
    # matching the p02_0005 composite index in the actual database.
    __table_args__ = (Index("ix_work_tasks_org_ref", "org_id", "ref", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    field_id: Mapped[str] = mapped_column(ForeignKey("fields.id"), index=True)
    ref: Mapped[str] = mapped_column(String(64))
    operation: Mapped[str] = mapped_column(String(32), default="HARVEST")
    required_area_ac: Mapped[float] = mapped_column(AREA)
    remaining_area_ac: Mapped[float] = mapped_column(AREA)
    readiness: Mapped[str] = mapped_column(String(16), default="UNKNOWN")
    window_start_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    window_end_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    required_capability: Mapped[str] = mapped_column(String(32), default="HARVEST")
    priority: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="PENDING")  # PENDING|IN_PROGRESS|DONE
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    # True when this row was created by a demo-mode workflow (reset safety:
    # DERIVED + demo rows belong to the disposable demo environment).
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(200))


class DomainEvent(Base):
    """Transactional domain change events for the later planner (CONTRACTS §5).
    Minimal typed payload, org-scoped — no cross-org data, no private detail."""

    __tablename__ = "domain_events"

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    schema_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    occurred_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    correlation_id: Mapped[str] = mapped_column(String(64))
    resource_type: Mapped[str] = mapped_column(String(32))
    resource_ref: Mapped[str] = mapped_column(String(64))
    resource_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text)
    demo: Mapped[bool] = mapped_column(Boolean, default=True)
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
