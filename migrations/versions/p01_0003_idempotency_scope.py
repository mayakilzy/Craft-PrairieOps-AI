"""P01 review-01: scope consent idempotency keys to the owner organization.

The original unique index was global on idempotency_key, and the handler
looked a key up before checking ownership — a key reused across tenants
leaked another organization's grant. This migration replaces it with a
composite unique index on (owner_org_id, idempotency_key) so retries are
idempotent per organization only. Audit event ids derive their
deterministic id from (key, action, org) in code — no schema change needed
there (event_id stays the primary key).

Revision ID: p01_0003
Revises: p01_0002
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "p01_0003"
down_revision: str | None = "p01_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_consent_grants_idempotency_key", table_name="consent_grants")
    op.create_index(
        "ix_consent_grants_owner_key",
        "consent_grants",
        ["owner_org_id", "idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_consent_grants_owner_key", table_name="consent_grants")
    op.create_index(
        "ix_consent_grants_idempotency_key",
        "consent_grants",
        ["idempotency_key"],
        unique=True,
    )
