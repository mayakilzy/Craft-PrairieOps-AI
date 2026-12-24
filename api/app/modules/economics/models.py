"""P05 economics and decision-memory models (ENGINES §5).

Scenario branches are immutable what-if inputs referencing a verified
planning snapshot; decisions record authorized, version-specific plan
approvals (retained with superseded/withdrawn states); outcome
observations record actual work/cost evidence independently of modeled
results — never as proof of causal savings.
"""

import datetime as dt

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base, TimestampMixin


class ScenarioBranch(TimestampMixin, Base):
    """One immutable what-if branch referencing a planning snapshot
    (ENGINES §4): typed assumption changes, deterministic modeled run,
    explicit scope and provenance. Live/approved data is never mutated."""

    __tablename__ = "scenario_branches"
    __table_args__ = (Index("ix_scenario_branches_org", "org_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # The immutable planning snapshot this branch forks from.
    base_snapshot_id: Mapped[str] = mapped_column(ForeignKey("plan_snapshots.id"), nullable=False)
    base_plan_id: Mapped[str | None] = mapped_column(ForeignKey("plan_results.id"), nullable=True)
    # Typed what-if changes (P04 replan change vocabulary + economics
    # inputs) recorded verbatim — the branch is the input record.
    changes_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    # SAVED | DISCARDED (discard is explicit; the record is retained for
    # audit and never silently deleted).
    status: Mapped[str] = mapped_column(String(16), default="SAVED", nullable=False)
    # The deterministic MODELED planner run for this branch (if run).
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope: Mapped[str] = mapped_column(String(32), default="PLANNER_WHAT_IF")
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("app_users.id"), nullable=True
    )
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class DecisionRecord(TimestampMixin, Base):
    """One authorized, version-specific plan approval (ENGINES §5.2).

    Approval requires the exact current candidate version, independent
    verification and current data; partial approval needs the explicit
    unmet acknowledgment. Previous versions are retained with
    SUPERSEDED/WITHDRAWN states — never overwritten."""

    __tablename__ = "decision_records"
    __table_args__ = (Index("ix_decisions_org_plan", "org_id", "plan_id", "approved_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plan_results.id"), nullable=False)
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("plan_snapshots.id"), nullable=False)
    approved_by_user_id: Mapped[str] = mapped_column(ForeignKey("app_users.id"), nullable=False)
    approved_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # ACTIVE | SUPERSEDED | WITHDRAWN
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", nullable=False)
    partial: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # The explicitly acknowledged unmet work [{task_id, unmet_ac, reason}].
    acknowledged_unmet_json: Mapped[str] = mapped_column(Text, default="[]")
    rationale: Mapped[str] = mapped_column(Text, default="")
    superseded_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    withdraw_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin: Mapped[str] = mapped_column(String(16), default="DERIVED")
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class OutcomeObservation(TimestampMixin, Base):
    """One actual observation of completed work/cost with evidence and
    provenance (ENGINES §5.2). Modeled results are shown beside these —
    never blended — and a modeled advantage is never labeled a realized
    saving. Corrections are new versions (correction_of), not edits."""

    __tablename__ = "outcome_observations"
    __table_args__ = (Index("ix_outcomes_org_plan", "org_id", "plan_id", "observed_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    plan_id: Mapped[str | None] = mapped_column(ForeignKey("plan_results.id"), nullable=True)
    decision_id: Mapped[str | None] = mapped_column(
        ForeignKey("decision_records.id"), nullable=True
    )
    task_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    completed_area_ac: Mapped[float] = mapped_column(default=0.0, nullable=False)
    hours: Mapped[float | None] = mapped_column(nullable=True)
    cost_cad: Mapped[str | None] = mapped_column(nullable=True)
    # USER_ENTRY | INVOICE | SENSOR (evidence type, ENGINES §5.2)
    evidence_type: Mapped[str] = mapped_column(String(16), default="USER_ENTRY")
    evidence_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    observed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    correction_of_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    origin: Mapped[str] = mapped_column(String(16), default="DERIVED")
    demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
