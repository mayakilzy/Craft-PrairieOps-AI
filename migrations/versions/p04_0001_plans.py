"""P04: plan snapshots and plan results.

Revision ID: p04_0001
Revises: p03_0007
Create Date: 2026-12-24

Forward-only P04 schema: immutable plan_snapshots (normalized inputs,
JSON) and versioned plan_results (assignments/unmet/objective/solver
metadata in JSON, fork lineage via parent_plan_id, outdated lifecycle).
"""

import sqlalchemy as sa
from alembic import op

revision = "p04_0001"
down_revision = "p03_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "plan_snapshots",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("case_id", sa.String(64)),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False, server_default="DERIVED"),
        sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_user_id", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_plan_snapshots_org", "plan_snapshots", ["org_id", "created_at"])
    op.create_index("ix_plan_snapshots_org_id", "plan_snapshots", ["org_id"])

    op.create_table(
        "plan_results",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("snapshot_id", sa.String(36), sa.ForeignKey("plan_snapshots.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("plan_type", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("execution_ready", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("outdated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("outdated_reason", sa.String(200)),
        sa.Column("first_outdated_at", sa.DateTime(timezone=True)),
        sa.Column("parent_plan_id", sa.String(36), sa.ForeignKey("plan_results.id")),
        sa.Column("origin", sa.String(16), nullable=False, server_default="DERIVED"),
        sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_user_id", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_plan_results_org", "plan_results", ["org_id", "created_at"])
    op.create_index("ix_plan_results_org_id", "plan_results", ["org_id"])
    op.create_index("ix_plan_results_snapshot", "plan_results", ["snapshot_id"])
    op.create_index("ix_plan_results_parent", "plan_results", ["parent_plan_id"])


def downgrade() -> None:
    op.drop_index("ix_plan_results_parent", table_name="plan_results")
    op.drop_index("ix_plan_results_snapshot", table_name="plan_results")
    op.drop_index("ix_plan_results_org_id", table_name="plan_results")
    op.drop_index("ix_plan_results_org", table_name="plan_results")
    op.drop_table("plan_results")
    op.drop_index("ix_plan_snapshots_org_id", table_name="plan_snapshots")
    op.drop_index("ix_plan_snapshots_org", table_name="plan_snapshots")
    op.drop_table("plan_snapshots")
