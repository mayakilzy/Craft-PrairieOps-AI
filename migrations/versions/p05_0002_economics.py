"""P05: economics and decision memory tables.

Revision ID: p05_0002
Revises: p04_0001
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "p05_0002"
down_revision = "p04_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scenario_branches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column(
            "base_snapshot_id", sa.String(36), sa.ForeignKey("plan_snapshots.id"), nullable=False
        ),
        sa.Column("base_plan_id", sa.String(36), sa.ForeignKey("plan_results.id"), nullable=True),
        sa.Column("changes_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("scope", sa.String(32), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("demo", sa.Boolean(), nullable=False),
        sa.Column("created_by_user_id", sa.String(36), sa.ForeignKey("app_users.id")),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_scenario_branches_org", "scenario_branches", ["org_id", "created_at"]
    )
    op.create_table(
        "decision_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plan_results.id"), nullable=False),
        sa.Column("plan_version", sa.Integer(), nullable=False),
        sa.Column(
            "snapshot_id", sa.String(36), sa.ForeignKey("plan_snapshots.id"), nullable=False
        ),
        sa.Column(
            "approved_by_user_id", sa.String(36), sa.ForeignKey("app_users.id"), nullable=False
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("partial", sa.Boolean(), nullable=False),
        sa.Column("acknowledged_unmet_json", sa.Text(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("superseded_by_id", sa.String(36), nullable=True),
        sa.Column("withdraw_reason", sa.Text(), nullable=True),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("demo", sa.Boolean(), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_decisions_org_plan", "decision_records", ["org_id", "plan_id", "approved_at"]
    )
    op.create_table(
        "outcome_observations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plan_results.id"), nullable=True),
        sa.Column(
            "decision_id", sa.String(36), sa.ForeignKey("decision_records.id"), nullable=True
        ),
        sa.Column("task_ref", sa.String(64), nullable=False),
        sa.Column("completed_area_ac", sa.Float(), nullable=False),
        sa.Column("hours", sa.Float(), nullable=True),
        sa.Column("cost_cad", sa.Float(), nullable=True),
        sa.Column("evidence_type", sa.String(16), nullable=False),
        sa.Column("evidence_ref", sa.Text(), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("correction_of_id", sa.String(36), nullable=True),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("demo", sa.Boolean(), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_outcomes_org_plan", "outcome_observations", ["org_id", "plan_id", "observed_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_outcomes_org_plan", table_name="outcome_observations")
    op.drop_table("outcome_observations")
    op.drop_index("ix_decisions_org_plan", table_name="decision_records")
    op.drop_table("decision_records")
    op.drop_index("ix_scenario_branches_org", table_name="scenario_branches")
    op.drop_table("scenario_branches")
