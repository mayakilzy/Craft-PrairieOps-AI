"""Governance module — identity, sessions, consent, audit, data requests.

Models live here; behavior lives in the routers and seeding. All seeded
users are SYNTHETIC demo personas. Records carry UTC timestamps
(CONTRACTS §1) and mutations are audited with minimal, redacted details.
"""

import datetime as dt
import enum

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ...clock import as_utc
from ...clock import utcnow as clock_utcnow
from ...db import Base, TimestampMixin, utcnow


class OrgType(enum.StrEnum):
    FARM = "FARM"
    INDUSTRIAL = "INDUSTRIAL"
    REGIONAL = "REGIONAL"
    SYSTEM = "SYSTEM"


class Organization(TimestampMixin, Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # Stable fixture ref (e.g. FARM_A); natural key for idempotent seeding.
    ref: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    org_type: Mapped[str] = mapped_column(String(16))
    display_name: Mapped[str] = mapped_column(String(200))
    demo_mode: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    source_ref: Mapped[str | None] = mapped_column(String(200))


class AppUser(TimestampMixin, Base):
    __tablename__ = "app_users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ref: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(200))
    # scrypt$N$r$p$salt$hash — demo credentials only, never a real identity.
    password_hash: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    source_ref: Mapped[str | None] = mapped_column(String(200))


class Membership(TimestampMixin, Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "org_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("app_users.id"), index=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    role: Mapped[str] = mapped_column(String(64))
    # Disabled memberships stop all access in that organization.
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")


class AuthSession(TimestampMixin, Base):
    __tablename__ = "auth_sessions"

    # sha256 of the opaque session token; the raw token only lives in a cookie.
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("app_users.id"), index=True)
    active_org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"))
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def is_valid(self) -> bool:
        return self.revoked_at is None and as_utc(self.expires_at) > clock_utcnow()


class ConsentPurpose(enum.StrEnum):
    SERVICE = "SERVICE"
    REGIONAL_AGG = "REGIONAL_AGG"
    TRAINING = "TRAINING"


class ConsentGrant(TimestampMixin, Base):
    """Default-deny sharing grant (CONTRACTS §2: ConsentGrant).

    SERVICE grants name an explicit recipient org. REGIONAL_AGG/TRAINING
    grants are purpose-scoped and separate — a service grant never implies
    aggregation or training eligibility.
    """

    __tablename__ = "consent_grants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    recipient_org_id: Mapped[str | None] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=True
    )
    purpose: Mapped[str] = mapped_column(String(16))
    # {"field_refs": [...], "categories": [...]} — the minimum shared fields.
    data_scope_json: Mapped[str] = mapped_column(Text)
    effective_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # Idempotency-Key from the creating request; retries return this grant.
    # Uniqueness is tenant-scoped (owner_org_id, idempotency_key) — created
    # by migration p01_0003 and mirrored here so the ORM metadata matches
    # the migrated schema exactly (review-02 Task 3).
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("app_users.id"))

    __table_args__ = (
        Index(
            "ix_consent_grants_owner_key",
            "owner_org_id",
            "idempotency_key",
            unique=True,
        ),
    )

    @property
    def is_active_now(self) -> bool:
        now = clock_utcnow()
        if self.revoked_at is not None or now < as_utc(self.effective_at):
            return False
        return self.expires_at is None or now < as_utc(self.expires_at)


class AuditEvent(Base):
    """Redacted, minimal audit record (CONTRACTS §2: AuditEvent).

    Stored once, transactionally with the mutation; event_id is unique so
    consumer retries are idempotent (CONTRACTS §5).
    """

    __tablename__ = "audit_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    # Organization scope of the event (owner org for consent/farm actions).
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    action: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str | None] = mapped_column(String(32))
    target_ref: Mapped[str | None] = mapped_column(String(100))
    occurred_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    correlation_id: Mapped[str] = mapped_column(String(32))
    details_json: Mapped[str] = mapped_column(Text, default="{}")


class DataRequestKind(enum.StrEnum):
    EXPORT = "EXPORT"
    DELETION = "DELETION"


class DataRequest(TimestampMixin, Base):
    """Owner-scoped export/deletion request record — explicitly PENDING.

    Recording a request is honest bookkeeping, never a claim of completed
    erasure or export delivery.
    """

    __tablename__ = "data_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), default="PENDING", nullable=False)
    requested_by_user_id: Mapped[str] = mapped_column(ForeignKey("app_users.id"))
    note: Mapped[str | None] = mapped_column(String(500))
