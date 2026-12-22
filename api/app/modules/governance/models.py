"""Governance module — identity primitives required by the demo seed.

Only the data model exists in P00 (organizations, users, memberships);
real authentication, roles and consent arrive in P01. Seeded rows are
SYNTHETIC demo data (see api/app/provenance.py).
"""

import enum

from sqlalchemy import Boolean, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base, TimestampMixin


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
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    source_ref: Mapped[str | None] = mapped_column(String(200))


class Membership(TimestampMixin, Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "org_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("app_users.id"), index=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    role: Mapped[str] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
