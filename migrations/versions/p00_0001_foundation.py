"""P00 foundation: organizations, users, memberships, seasons, fields, system state.

Revision ID: p00_0001
Revises:
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "p00_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("org_type", sa.String(16), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("demo_mode", sa.Boolean(), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("source_ref", sa.String(200), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_organizations_ref", "organizations", ["ref"], unique=True)

    op.create_table(
        "app_users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("source_ref", sa.String(200), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_app_users_ref", "app_users", ["ref"], unique=True)

    op.create_table(
        "memberships",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("app_users.id"), nullable=False),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("role", sa.String(64), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("user_id", "org_id"),
    )
    op.create_index("ix_memberships_user_id", "memberships", ["user_id"])
    op.create_index("ix_memberships_org_id", "memberships", ["org_id"])

    op.create_table(
        "seasons",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("region_id", sa.String(64), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=True),
        sa.Column("origin", sa.String(16), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_seasons_ref", "seasons", ["ref"], unique=True)

    op.create_table(
        "fields",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column(
            "owner_org_id",
            sa.String(36),
            sa.ForeignKey("organizations.id"),
            nullable=False,
        ),
        sa.Column("season_id", sa.String(36), sa.ForeignKey("seasons.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("crop_code", sa.String(64), nullable=False),
        sa.Column("declared_area_ac", sa.Numeric(10, 2), nullable=False),
        sa.Column("area_source", sa.String(32), nullable=False),
        sa.Column("geometry_json", sa.Text(), nullable=False),
        sa.Column("region_id", sa.String(64), nullable=True),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("source_ref", sa.String(200), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_fields_ref", "fields", ["ref"], unique=True)
    op.create_index("ix_fields_owner_org_id", "fields", ["owner_org_id"])

    op.create_table(
        "system_state",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value_json", sa.Text(), nullable=False),
        *_timestamps(),
    )


def downgrade() -> None:
    op.drop_table("system_state")
    op.drop_index("ix_fields_owner_org_id", table_name="fields")
    op.drop_index("ix_fields_ref", table_name="fields")
    op.drop_table("fields")
    op.drop_index("ix_seasons_ref", table_name="seasons")
    op.drop_table("seasons")
    op.drop_index("ix_memberships_org_id", table_name="memberships")
    op.drop_index("ix_memberships_user_id", table_name="memberships")
    op.drop_table("memberships")
    op.drop_index("ix_app_users_ref", table_name="app_users")
    op.drop_table("app_users")
    op.drop_index("ix_organizations_ref", table_name="organizations")
    op.drop_table("organizations")
