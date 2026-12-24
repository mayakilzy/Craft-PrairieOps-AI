"""P04 planner ORM models: immutable snapshots and versioned plan results.

CONTRACTS §2: PlanSnapshot holds the immutable normalized inputs (or
reproducible refs + versions); Plan holds one versioned result with
assignments, unmet work, warnings, objective and feasibility. Snapshots
are never mutated; replans fork a new snapshot with a parent link.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base, TimestampMixin


class PlanSnapshot(TimestampMixin, Base):
    """One immutable normalized planning input set (ENGINES §3.1)."""

    __tablename__ = "plan_snapshots"
    __table_args__ = (Index("ix_plan_snapshots_org", "org_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    schema_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # "FARM_DATA" (built from the live farm/signals modules, P03 contract)
    # or "CASE" (explicit scenario records, e.g. the reference fixture).
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64))
    # Immutable normalized snapshot JSON (tasks, machines, operators,
    # windows, constraints, assumptions, unknowns, provenance + versions).
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), default="DERIVED")
    # True when created by a demo-mode workflow (disposable on reset).
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36))


class PlanResult(TimestampMixin, Base):
    """One versioned plan result computed from exactly one snapshot."""

    __tablename__ = "plan_results"
    __table_args__ = (Index("ix_plan_results_org", "org_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("plan_snapshots.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # BASELINE (greedy), IMPROVED (search), REPLAN (forked candidate).
    plan_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # OK | PARTIAL | NO_FEASIBLE_PLAN (execution states, ENGINES §10).
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    # Immutable result JSON: assignments, unmet, totals, objective,
    # solver metadata, verification, diff (replans only).
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    execution_ready: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Outdated lifecycle (CONTRACTS §5): set when source data drifted or a
    # replan superseded this candidate; the snapshot itself never changes.
    outdated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    outdated_reason: Mapped[str | None] = mapped_column(String(200))
    first_outdated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Fork lineage: the plan this candidate replans.
    parent_plan_id: Mapped[str | None] = mapped_column(ForeignKey("plan_results.id"), index=True)
    origin: Mapped[str] = mapped_column(String(16), default="DERIVED")
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36))
