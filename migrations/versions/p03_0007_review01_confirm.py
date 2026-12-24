"""P03 review-01: work-window confirmation traceability.

Revision ID: p03_0007
Revises: p03_0006
Create Date: 2026-12-24

Small forward migration (review-01 Task 2): user-confirmed windows record
the confirming user, confirmation time and the assessment they were
confirmed from. All three columns are nullable — forecast candidates and
hypothetical scenarios stay unconfirmed. No existing column changes.
"""

import sqlalchemy as sa
from alembic import op

revision = "p03_0007"
down_revision = "p03_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("work_window_assessments") as batch:
        batch.add_column(sa.Column("confirmed_by_user_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("confirmed_from_assessment_id", sa.String(36), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("work_window_assessments") as batch:
        batch.drop_column("confirmed_from_assessment_id")
        batch.drop_column("confirmed_at")
        batch.drop_column("confirmed_by_user_id")
