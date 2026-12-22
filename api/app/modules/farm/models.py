"""Farm module — season and field records seeded from the demo fixture.

The digital twin (geometry validation, imports, profiles, resources) is owned
by P02; P00 stores the seeded GeoJSON as text and the declared synthetic area
exactly as the fixture provides (specs/ARCHITECTURE.md §1 permits local
GeoJSON handling in P00).
"""

from sqlalchemy import ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base, TimestampMixin


class Season(TimestampMixin, Base):
    __tablename__ = "seasons"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ref: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    year: Mapped[int] = mapped_column(Integer)
    region_id: Mapped[str | None] = mapped_column(String(64))
    timezone: Mapped[str | None] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")


class Field(TimestampMixin, Base):
    __tablename__ = "fields"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ref: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    owner_org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    season_id: Mapped[str] = mapped_column(ForeignKey("seasons.id"))
    name: Mapped[str] = mapped_column(String(200))
    crop_code: Mapped[str] = mapped_column(String(64))
    declared_area_ac: Mapped[float] = mapped_column(Numeric(10, 2))
    area_source: Mapped[str] = mapped_column(String(32), default="DECLARED")
    # GeoJSON (SRID 4326) stored as text in P00; spatial handling arrives in P02.
    geometry_json: Mapped[str] = mapped_column(Text)
    region_id: Mapped[str | None] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(16), default="SYNTHETIC")
    source_ref: Mapped[str | None] = mapped_column(String(200))
