"""P03: climate and crop signals tables.

Revision ID: p03_0006
Revises: p02_0005
Create Date: 2026-12-23

New org-scoped tables: weather_signals, operation_rules,
work_window_assessments, signal_source_state, baseline_evaluations.
No changes to existing tables.
"""

import sqlalchemy as sa
from alembic import op

revision = "p03_0006"
down_revision = "p02_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "weather_signals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("variable", sa.String(32), nullable=False),
        sa.Column("value", sa.Numeric(8, 4), nullable=False),
        sa.Column("unit", sa.String(16), nullable=False),
        sa.Column("forecast", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("quality", sa.String(16), nullable=False, server_default="OK"),
        sa.Column("coverage", sa.String(200), nullable=False, server_default="farm locality"),
        sa.Column("origin", sa.String(16), nullable=False, server_default="SYNTHETIC"),
        sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_weather_signals_org_id", "weather_signals", ["org_id"])
    op.create_index("ix_weather_signals_org_issued", "weather_signals", ["org_id", "issued_at"])

    op.create_table(
        "operation_rules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("rule_id", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("operation", sa.String(32), nullable=False, server_default="HARVEST"),
        sa.Column("crop_codes_json", sa.Text(), nullable=False, server_default='["*"]'),
        sa.Column(
            "requires_confirmed_readiness", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("conditions_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column(
            "validation_status", sa.String(24), nullable=False, server_default="ILLUSTRATIVE_DEMO"
        ),
        sa.Column("limitations", sa.Text(), nullable=False, server_default=""),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_by_user_id", sa.String(36), sa.ForeignKey("app_users.id"), nullable=False
        ),
        sa.Column("origin", sa.String(16), nullable=False, server_default="DERIVED"),
        sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_operation_rules_org_id", "operation_rules", ["org_id"])
    op.create_index(
        "ix_operation_rules_org_rid_ver",
        "operation_rules",
        ["org_id", "rule_id", "version"],
        unique=True,
    )

    op.create_table(
        "work_window_assessments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("field_id", sa.String(36), sa.ForeignKey("fields.id"), nullable=False),
        sa.Column("rule_id", sa.String(64), nullable=False),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column("slot_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("slot_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("reasons_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("provenance", sa.String(24), nullable=False),
        sa.Column("signal_id", sa.String(36), sa.ForeignKey("weather_signals.id")),
        sa.Column("signal_state", sa.String(16), nullable=False),
        sa.Column("readiness_status", sa.String(16), nullable=False),
        sa.Column("hard_closures_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("assumed_inputs_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("execution_ready", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("stale", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("stale_reason", sa.String(64)),
        sa.Column("origin", sa.String(16), nullable=False, server_default="DERIVED"),
        sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_work_window_assessments_org_id", "work_window_assessments", ["org_id"])
    op.create_index("ix_work_window_assessments_field_id", "work_window_assessments", ["field_id"])
    op.create_index(
        "ix_work_windows_org_field",
        "work_window_assessments",
        ["org_id", "field_id", "slot_start_at"],
    )

    op.create_table(
        "signal_source_state",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column("cached_signal_id", sa.String(36), sa.ForeignKey("weather_signals.id")),
        sa.Column("origin", sa.String(16), nullable=False, server_default="SYNTHETIC"),
        sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_signal_source_state_org", "signal_source_state", ["org_id"], unique=True)

    op.create_table(
        "baseline_evaluations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "method", sa.String(64), nullable=False, server_default="constant empirical train rate"
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("train_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("test_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("train_rate", sa.Numeric(8, 4)),
        sa.Column("brier", sa.Numeric(8, 4)),
        sa.Column("coverage_pct", sa.Numeric(5, 2)),
        sa.Column("lineage_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("split_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("limitations", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_by_user_id", sa.String(36), sa.ForeignKey("app_users.id"), nullable=False
        ),
        sa.Column("origin", sa.String(16), nullable=False, server_default="DERIVED"),
        sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_baseline_evals_org_id", "baseline_evaluations", ["org_id"])
    op.create_index("ix_baseline_evals_org_version", "baseline_evaluations", ["org_id", "version"])


def downgrade() -> None:
    op.drop_index("ix_baseline_evals_org_version", table_name="baseline_evaluations")
    op.drop_index("ix_baseline_evals_org_id", table_name="baseline_evaluations")
    op.drop_table("baseline_evaluations")
    op.drop_index("ix_signal_source_state_org", table_name="signal_source_state")
    op.drop_table("signal_source_state")
    op.drop_index("ix_work_windows_org_field", table_name="work_window_assessments")
    op.drop_index("ix_work_window_assessments_field_id", table_name="work_window_assessments")
    op.drop_index("ix_work_window_assessments_org_id", table_name="work_window_assessments")
    op.drop_table("work_window_assessments")
    op.drop_index("ix_operation_rules_org_rid_ver", table_name="operation_rules")
    op.drop_index("ix_operation_rules_org_id", table_name="operation_rules")
    op.drop_table("operation_rules")
    op.drop_index("ix_weather_signals_org_issued", table_name="weather_signals")
    op.drop_index("ix_weather_signals_org_id", table_name="weather_signals")
    op.drop_table("weather_signals")
