"""Idempotent demo seeding from master-plan/fixtures/seed_scenario.json.

The seed is deterministic: fixture refs map to stable UUIDs, so re-running
never duplicates rows (P00-T03) and the demo reset is confined to a database
that is both marked demo-seeded and running with DEMO_MODE=true (P00-T06).
All rows are labelled SYNTHETIC with their source (provenance).
"""

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...ids import demo_uuid
from ...provenance import DEMO_SEED_ORIGIN
from ...security import hash_password
from ..farm.models import Field, Season
from ..governance.models import (
    AppUser,
    AuditEvent,
    AuthSession,
    ConsentGrant,
    DataRequest,
    Membership,
    Organization,
)
from ..system.models import SystemState

FIXTURE_RELATIVE_PATH = Path("master-plan/fixtures/seed_scenario.json")
SEED_STATE_KEY = "demo_seed"

ROLE_LABELS = {
    "FARM_OWNER": "Farm Owner",
    "FARM_MANAGER": "Farm Manager",
    "FARM_OPERATOR": "Farm Operator",
    "FARM_ADVISOR": "Farm Advisor",
    "INDUSTRIAL_ADMIN": "Industrial Admin",
    "SERVICE_DISPATCHER": "Service Dispatcher",
    "MANUFACTURER_ANALYST": "Manufacturer Analyst",
    "REGIONAL_ANALYST": "Regional Analyst",
    "REGIONAL_ADMIN": "Regional Admin",
    "PLATFORM_ADMIN": "Platform Admin",
}

_REQUIRED_KEYS = (
    "schema_version",
    "origin",
    "organizations",
    "memberships",
    "season",
    "fields",
)


def fixture_path(repo_root: Path) -> Path:
    return repo_root / FIXTURE_RELATIVE_PATH


def load_fixture(repo_root: Path) -> dict[str, Any]:
    """Read and structurally validate the seed fixture."""
    path = fixture_path(repo_root)
    data = json.loads(path.read_text(encoding="utf-8"))
    missing = [k for k in _REQUIRED_KEYS if k not in data]
    if missing:
        raise ValueError(f"seed fixture missing keys: {missing}")
    if data["schema_version"] != 1:
        raise ValueError(f"unsupported seed fixture schema_version: {data['schema_version']}")
    if data["origin"] != "SYNTHETIC":
        raise ValueError("P00 seeding only accepts fixtures with origin SYNTHETIC")
    org_refs = {o["id"] for o in data["organizations"]}
    for m in data["memberships"]:
        if m["org"] not in org_refs:
            raise ValueError(f"membership references unknown org {m['org']}")
    for f in data["fields"]:
        if f["owner_org"] not in org_refs:
            raise ValueError(f"field {f['id']} references unknown org {f['owner_org']}")
        if f["season_id"] != data["season"]["id"]:
            raise ValueError(f"field {f['id']} references unknown season {f['season_id']}")
        if float(f["declared_area_ac"]) < 0:
            raise ValueError(f"field {f['id']} has negative declared area")
        if not isinstance(f.get("geometry"), dict) or f["geometry"].get("type") not in (
            "Polygon",
            "MultiPolygon",
        ):
            raise ValueError(f"field {f['id']} has invalid GeoJSON geometry")
    return data


def _fixture_sha256(repo_root: Path) -> str:
    return hashlib.sha256(fixture_path(repo_root).read_bytes()).hexdigest()


def seed_database(session: Session, repo_root: Path) -> dict[str, int]:
    """Upsert all demo records inside the caller's transaction; return counts."""
    data = load_fixture(repo_root)
    origin = DEMO_SEED_ORIGIN.value
    source = str(FIXTURE_RELATIVE_PATH)

    orgs_by_ref: dict[str, Organization] = {}
    for item in data["organizations"]:
        org = session.scalar(select(Organization).where(Organization.ref == item["id"]))
        if org is None:
            org = Organization(
                id=demo_uuid("org", item["id"]),
                ref=item["id"],
            )
            session.add(org)
        org.org_type = item["type"]
        org.display_name = item["name"]
        org.demo_mode = True
        org.origin = origin
        org.source_ref = source
        orgs_by_ref[item["id"]] = org

    users_by_ref: dict[str, AppUser] = {}
    for item in data["memberships"]:
        user = session.scalar(select(AppUser).where(AppUser.ref == item["user_id"]))
        if user is None:
            user = AppUser(
                id=demo_uuid("user", item["user_id"]),
                ref=item["user_id"],
            )
            session.add(user)
        org = orgs_by_ref[item["org"]]
        role_label = ROLE_LABELS.get(item["role"], item["role"].replace("_", " ").title())
        user.display_name = f"{org.display_name} — {role_label}"
        # Demo-only credentials: pattern demo-<REF>, documented in README.
        user.password_hash = hash_password(f"demo-{user.ref}")
        user.is_active = True
        user.origin = origin
        user.source_ref = source
        users_by_ref[item["user_id"]] = user

    for item in data["memberships"]:
        user = users_by_ref[item["user_id"]]
        org = orgs_by_ref[item["org"]]
        membership = session.scalar(
            select(Membership).where(Membership.user_id == user.id, Membership.org_id == org.id)
        )
        if membership is None:
            membership = Membership(id=demo_uuid("membership", f"{user.ref}:{org.ref}"))
            session.add(membership)
        membership.user_id = user.id
        membership.org_id = org.id
        membership.role = item["role"]
        membership.is_active = True
        membership.origin = origin

    season_data = data["season"]
    season = session.scalar(select(Season).where(Season.ref == season_data["id"]))
    if season is None:
        season = Season(id=demo_uuid("season", season_data["id"]), ref=season_data["id"])
        session.add(season)
    season.year = season_data["year"]
    season.region_id = data.get("region_id")
    season.timezone = data.get("timezone")
    season.origin = origin

    for item in data["fields"]:
        field = session.scalar(select(Field).where(Field.ref == item["id"]))
        if field is None:
            field = Field(id=demo_uuid("field", item["id"]), ref=item["id"])
            session.add(field)
        field.owner_org_id = orgs_by_ref[item["owner_org"]].id
        field.season_id = season.id
        field.name = item["name"]
        field.crop_code = item["crop"]
        field.declared_area_ac = item["declared_area_ac"]
        field.area_source = "DECLARED"
        field.geometry_json = json.dumps(item["geometry"])
        field.region_id = data.get("region_id")
        field.origin = origin
        field.source_ref = source

    session.flush()
    counts = {
        "organizations": len(data["organizations"]),
        "users": len({m["user_id"] for m in data["memberships"]}),
        "memberships": len(data["memberships"]),
        "seasons": 1,
        "fields": len(data["fields"]),
    }
    _write_seed_marker(session, repo_root, counts)
    return counts


def _write_seed_marker(session: Session, repo_root: Path, counts: dict[str, int]) -> None:
    marker = {
        "fixture": str(FIXTURE_RELATIVE_PATH),
        "fixture_sha256": _fixture_sha256(repo_root),
        "seeded_at": dt.datetime.now(dt.UTC).isoformat(),
        "demo": True,
        "counts": counts,
    }
    state = session.get(SystemState, SEED_STATE_KEY)
    if state is None:
        state = SystemState(key=SEED_STATE_KEY)
        session.add(state)
    state.value_json = json.dumps(marker)


def read_seed_marker(session: Session) -> dict[str, Any] | None:
    state = session.get(SystemState, SEED_STATE_KEY)
    if state is None:
        return None
    return json.loads(state.value_json)


class ResetRefused(Exception):
    """Raised when a demo reset would not be confined to the demo database (P00-T06)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def ensure_reset_allowed(settings, session: Session) -> dict[str, Any]:
    """Guard shared by the API endpoint and the CLI: demo mode + demo-seeded DB."""
    if not settings.demo_mode:
        raise ResetRefused(
            "demo_disabled",
            "Demo reset is refused: PRAIRIEOPS_DEMO_MODE is not enabled. "
            "Reset is confined to the isolated demo environment.",
        )
    marker = read_seed_marker(session)
    if not marker or not marker.get("demo"):
        raise ResetRefused(
            "not_demo_database",
            "Demo reset is refused: this database is not marked as a demo-seeded "
            "database; reset would not be confined to demo data.",
        )
    return marker


def reset_demo_database(session: Session, repo_root: Path) -> dict[str, Any]:
    """Delete all seeded demo rows and reseed. Caller must first run guards."""
    # Children first (FK order); governance tables are demo-scoped too.
    # system seed marker is rewritten by seeding.
    for model in (
        DataRequest,
        AuditEvent,
        ConsentGrant,
        AuthSession,
        Field,
        Membership,
        Season,
        AppUser,
        Organization,
    ):
        for row in session.scalars(select(model)):
            session.delete(row)
    session.flush()
    counts = seed_database(session, repo_root)
    marker = read_seed_marker(session) or {}
    return {"reset_at": marker.get("seeded_at"), "counts": counts}
