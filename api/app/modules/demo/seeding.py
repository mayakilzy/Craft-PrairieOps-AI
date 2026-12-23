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
from ..farm import geo
from ..farm.models import (
    CropReadiness,
    DomainEvent,
    FarmProfile,
    Field,
    Machine,
    OperatorResource,
    ResourceAvailability,
    Season,
    StorageTransport,
    WorkTask,
)
from ..governance.models import (
    AppUser,
    AuditEvent,
    AuthSession,
    ConsentGrant,
    DataRequest,
    Membership,
    Organization,
)
from ..signals.models import (
    BaselineEvaluation,
    OperationRule,
    SignalSourceState,
    WeatherSignal,
    WorkWindowAssessment,
)
from ..system.models import SystemState

FIXTURE_RELATIVE_PATH = Path("master-plan/fixtures/seed_scenario.json")
PLANNER_RELATIVE_PATH = Path("master-plan/fixtures/planner_case.json")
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
    # Fail closed on any fixture reference that collides with a
    # non-synthetic record — before a single row is mutated (review-02 Task 1).
    _ensure_no_fixture_conflicts(session, data, origin)
    _ensure_no_planner_conflicts(session, origin)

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
            org = orgs_by_ref[item["org"]]
            role_label = ROLE_LABELS.get(item["role"], item["role"].replace("_", " ").title())
            user = AppUser(
                id=demo_uuid("user", item["user_id"]),
                ref=item["user_id"],
                display_name=f"{org.display_name} — {role_label}",
                # Demo-only credentials: pattern demo-<REF>, documented in
                # README; is_active defaults to True on insert.
                password_hash=hash_password(f"demo-{item['user_id']}"),
            )
            session.add(user)
        # Review-01 Task 5: existing users are never "re-initialized" by
        # ordinary seeding — a changed password hash, a disabled account or
        # a renamed user survives seed re-runs. Reset (a separate, guarded
        # operation) is the only path that restores fixture defaults.
        user.origin = origin
        user.source_ref = source
        users_by_ref[item["user_id"]] = user

    for item in data["memberships"]:
        user = users_by_ref[item["user_id"]]
        org = orgs_by_ref[item["org"]]
        membership = session.scalar(
            select(Membership).where(Membership.user_id == user.id, Membership.org_id == org.id)
        )
        if membership is not None and membership.origin != origin:
            # Same fail-closed rule for pair-matched records; the caller's
            # transaction is never committed on this path.
            raise SeedConflict(
                "conflicting_fixture_reference",
                f"Seed refused: the membership {user.ref}@{org.ref} already belongs "
                "to a non-synthetic record; seeding must not relabel or overwrite it.",
            )
        if membership is None:
            # Missing records are initialized with their fixture values
            # (review-01 Task 5).
            membership = Membership(
                id=demo_uuid("membership", f"{user.ref}:{org.ref}"),
                user_id=user.id,
                org_id=org.id,
                role=item["role"],
                is_active=True,
                origin=origin,
            )
            session.add(membership)
        # Existing memberships keep their role and active flag: re-seeding
        # must not silently undo team-management changes.

    # Create-only seeding (review-01 Task 5): an existing season keeps the
    # values it was given — operational edits survive an ordinary re-seed;
    # the demo reset (delete + reseed) is the explicit restore path.
    season_data = data["season"]
    season = session.scalar(select(Season).where(Season.ref == season_data["id"]))
    if season is None:
        season = Season(
            id=demo_uuid("season", season_data["id"]),
            ref=season_data["id"],
            year=season_data["year"],
            region_id=data.get("region_id"),
            timezone=data.get("timezone"),
            origin=origin,
            demo=True,
        )
        session.add(season)

    for item in data["fields"]:
        # Org-scoped lookup (review-01 Task 4): another organization's
        # field with the same ref is a different record entirely. Existing
        # fields keep their values — create-only seeding.
        owner_org = orgs_by_ref[item["owner_org"]]
        field = session.scalar(
            select(Field).where(Field.ref == item["id"], Field.owner_org_id == owner_org.id)
        )
        if field is not None:
            continue
        field = Field(id=demo_uuid("field", item["id"]), ref=item["id"])
        session.add(field)
        field.owner_org_id = owner_org.id
        field.season_id = season.id
        field.name = item["name"]
        field.crop_code = item["crop"]
        field.declared_area_ac = item["declared_area_ac"]
        field.area_source = "DECLARED"
        field.geometry_json = json.dumps(item["geometry"])
        field.region_id = data.get("region_id")
        field.origin = origin
        field.source_ref = source
        field.state = "ACTIVE"
        field.state_version = 1
        field.demo = True
        # P02: the seeded geometry is validated by the same engine the API
        # uses; declared and computed acreage stay separate (ENGINES §1 —
        # the fixture deliberately does not match them).
        geo_result = geo.validate_geometry(item["geometry"])
        if geo_result.valid:
            field.computed_area_ac = geo_result.computed_area_ac
            field.area_comparison = geo.compare_area(
                item["declared_area_ac"], geo_result.computed_area_ac
            )["status"]
        else:
            field.computed_area_ac = None
            field.area_comparison = "DECLARED_ONLY"

    _seed_farm_profiles(session, data, orgs_by_ref)
    _seed_planner_resources(session, repo_root, orgs_by_ref, season, origin, source)
    _seed_signals(session, data, orgs_by_ref, origin)

    session.flush()
    counts = {
        "organizations": len(data["organizations"]),
        "users": len({m["user_id"] for m in data["memberships"]}),
        "memberships": len(data["memberships"]),
        "seasons": 1,
        "fields": len(data["fields"]),
        "signals": 2 * len({item["owner_org"] for item in data["fields"]}),
    }
    _write_seed_marker(session, repo_root, counts)
    return counts


def _seed_signals(session: Session, data: dict, orgs_by_ref: dict, origin: str) -> None:
    """P03 synthetic weather: one fresh + one expired signal per farm org,
    SYNTHETIC source state and the illustrative DEMO_R1 rule from
    signals_case.json (visibly labeled, never agronomic guidance).

    The fresh signal is issued at seed time and expires three hours later —
    the demo then shows honest staleness until an authorized refresh."""
    farm_refs = sorted({item["owner_org"] for item in data["fields"]})
    owner_by_org = {
        m["org"]: m["user_id"]
        for m in data["memberships"]
        if m["org"] in farm_refs and "OWNER" in m.get("role", "")
    }
    now = dt.datetime.now(dt.UTC)
    issued = now.replace(minute=0, second=0, microsecond=0)
    for org_ref in farm_refs:
        org = orgs_by_ref[org_ref]
        existing = session.scalar(
            select(WeatherSignal.id).where(WeatherSignal.org_id == org.id).limit(1)
        )
        if existing is None:  # insert-only; refresh creates newer rows
            session.add(
                WeatherSignal(
                    id=demo_uuid("signal", f"{org_ref}:precip:fresh"),
                    org_id=org.id,
                    variable="precip_probability",
                    value=0.20,
                    unit="fraction",
                    forecast=True,
                    issued_at=issued,
                    valid_from=issued,
                    valid_to=issued + dt.timedelta(hours=1),
                    expires_at=issued + dt.timedelta(hours=3),
                    source="AgentCraft synthetic demo",
                    origin=origin,
                    demo=True,
                )
            )
            session.add(
                WeatherSignal(
                    id=demo_uuid("signal", f"{org_ref}:precip:expired"),
                    org_id=org.id,
                    variable="precip_probability",
                    value=0.55,
                    unit="fraction",
                    forecast=True,
                    issued_at=issued - dt.timedelta(hours=5),
                    valid_from=issued - dt.timedelta(hours=5),
                    valid_to=issued - dt.timedelta(hours=4),
                    expires_at=issued - dt.timedelta(hours=2),
                    source="AgentCraft synthetic demo",
                    origin=origin,
                    demo=True,
                )
            )
        state = session.scalar(select(SignalSourceState).where(SignalSourceState.org_id == org.id))
        if state is None:
            state = SignalSourceState(
                id=demo_uuid("sigstate", org_ref),
                org_id=org.id,
            )
            session.add(state)
        state.mode = "SYNTHETIC"
        state.state = "OK"
        state.last_attempt_at = now
        state.last_success_at = now
        state.last_error = None
        state.cached_signal_id = demo_uuid("signal", f"{org_ref}:precip:fresh")
        state.origin = origin
        state.demo = True
        rule = session.scalar(
            select(OperationRule).where(
                OperationRule.org_id == org.id, OperationRule.rule_id == "DEMO_R1"
            )
        )
        if rule is None:
            session.add(
                OperationRule(
                    id=demo_uuid("rule", f"{org_ref}:DEMO_R1"),
                    org_id=org.id,
                    rule_id="DEMO_R1",
                    version=1,
                    operation="HARVEST",
                    crop_codes_json='["*"]',
                    requires_confirmed_readiness=True,
                    conditions_json='{"max_precip_probability": 0.30, "freshness_required": true}',
                    validation_status="ILLUSTRATIVE_DEMO",
                    limitations=(
                        "Illustrative operation threshold, not agronomic guidance "
                        "(master-plan/fixtures/signals_case.json)."
                    ),
                    created_by_user_id=demo_uuid("user", owner_by_org.get(org_ref, "U_PLATFORM")),
                    origin=origin,
                    demo=True,
                )
            )


def _seed_farm_profiles(session: Session, data: dict, orgs_by_ref: dict) -> None:
    """Farm setup for every org that owns fields (FARM-01: region/timezone/units)."""
    org_refs_with_fields = {item["owner_org"] for item in data["fields"]}
    for org_ref in sorted(org_refs_with_fields):
        if (
            session.scalar(select(FarmProfile).where(FarmProfile.org_id == orgs_by_ref[org_ref].id))
            is not None
        ):
            continue  # existing profiles keep their settings (review-01 Task 5)
        session.add(
            FarmProfile(
                id=demo_uuid("profile", org_ref),
                org_id=orgs_by_ref[org_ref].id,
                region_id=data.get("region_id"),
                timezone=data.get("timezone"),
                area_unit="ac",
                origin="SYNTHETIC",
                demo=True,
            )
        )


def _seed_planner_resources(
    session: Session,
    repo_root: Path,
    orgs_by_ref: dict,
    season: Season,
    origin: str,
    source: str,
) -> None:
    """FARM_A resources and work from master-plan/fixtures/planner_case.json
    (seed fixture instruction: transform stable fixture IDs into scoped DB
    identifiers). Availability intervals and task windows are derived from
    the fixture's slot indexes against its horizon — no invented data."""
    planner_path = repo_root / "master-plan" / "fixtures" / "planner_case.json"
    if not planner_path.is_file():
        return
    case = json.loads(planner_path.read_text())
    farm_org = orgs_by_ref.get("FARM_A")
    if farm_org is None:
        return
    horizon = dt.datetime.fromisoformat(case["horizon_start"].replace("Z", "+00:00"))
    slot = dt.timedelta(minutes=case["slot_minutes"])

    def _slot_bounds(slot_indexes: list[int]) -> tuple[dt.datetime, dt.datetime]:
        return horizon + slot * min(slot_indexes), horizon + slot * (max(slot_indexes) + 1)

    # Sessions run with autoflush=False; flush the pending field rows so the
    # task seeding below can see them.
    session.flush()
    field_by_ref = {
        f.ref: f for f in session.scalars(select(Field).where(Field.owner_org_id == farm_org.id))
    }

    for machine in case["machines"]:
        # Org-scoped lookup + create-only (review-01 Tasks 4+5): existing
        # resources keep their values — operational edits survive re-seeding.
        row = session.scalar(
            select(Machine).where(Machine.ref == machine["id"], Machine.org_id == farm_org.id)
        )
        if row is None:
            row = Machine(
                id=demo_uuid("machine", machine["id"]),
                org_id=farm_org.id,
                ref=machine["id"],
                name=f"Demo combine {machine['id']}",
                equipment_type="COMBINE",
                capabilities_json=json.dumps(machine["capabilities"]),
                rate_ac_per_h=machine["rate_ac_per_h"],
                rate_unit=case["rate_unit"],
                status="ACTIVE",
                origin=origin,
                source_ref=str(PLANNER_RELATIVE_PATH),
                demo=True,
            )
            session.add(row)
        start, end = _slot_bounds(machine["available_slots"])
        _upsert_availability(session, farm_org, "MACHINE", machine["id"], start, end, origin)

    for operator in case["operators"]:
        row = session.scalar(
            select(OperatorResource).where(
                OperatorResource.ref == operator["id"], OperatorResource.org_id == farm_org.id
            )
        )
        if row is None:
            row = OperatorResource(
                id=demo_uuid("operator", operator["id"]),
                org_id=farm_org.id,
                ref=operator["id"],
                name=f"Demo operator {operator['id']}",
                capabilities_json=json.dumps(operator["capabilities"]),
                max_scheduled_hours=operator["max_scheduled_hours"],
                status="ACTIVE",
                origin=origin,
                source_ref=str(PLANNER_RELATIVE_PATH),
                demo=True,
            )
            session.add(row)
        start, end = _slot_bounds(operator["available_slots"])
        _upsert_availability(session, farm_org, "OPERATOR", operator["id"], start, end, origin)

    for task in case["tasks"]:
        field = field_by_ref.get(task["id"])
        if field is None:
            continue
        row = session.scalar(
            select(WorkTask).where(WorkTask.org_id == farm_org.id, WorkTask.ref == task["id"])
        )
        if row is not None:
            # Task progress survives an ordinary re-seed (review-01 Task 5).
            continue
        start, end = _slot_bounds(task["eligible_slots"])
        session.add(
            WorkTask(
                id=demo_uuid("task", task["id"]),
                org_id=farm_org.id,
                field_id=field.id,
                ref=task["id"],
                operation=case["operation"],
                required_area_ac=task["remaining_area_ac"],
                remaining_area_ac=task["remaining_area_ac"],
                # Fixture readiness is confirmed for the demo only; kept labeled.
                readiness="READY",
                window_start_at=start,
                window_end_at=end,
                required_capability=task["required_capability"],
                priority=case["priority"]["default"],
                status="PENDING",
                origin=origin,
                source_ref=str(PLANNER_RELATIVE_PATH),
                demo=True,
            )
        )


def _upsert_availability(
    session: Session,
    farm_org,
    resource_type: str,
    resource_ref: str,
    start: dt.datetime,
    end: dt.datetime,
    origin: str,
) -> None:
    row = session.scalar(
        select(ResourceAvailability).where(
            ResourceAvailability.org_id == farm_org.id,
            ResourceAvailability.resource_type == resource_type,
            ResourceAvailability.resource_ref == resource_ref,
        )
    )
    if row is None:
        # Insert-only: an existing interval may have been edited or
        # removed by the operator — re-seeding must not overwrite that
        # (review-01 Task 5). The demo reset restores fixture state.
        row = ResourceAvailability(
            id=demo_uuid("availability", f"{resource_type}:{resource_ref}"),
            org_id=farm_org.id,
            resource_type=resource_type,
            resource_ref=resource_ref,
            start_at=start,
            end_at=end,
            status="AVAILABLE",
            source="FIXTURE",
            origin=origin,
            demo=True,
        )
        session.add(row)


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


class SeedConflict(Exception):
    """Raised when a fixture reference collides with a non-synthetic record.

    Fail-closed (review-02 Task 1): seeding must never relabel, overwrite or
    attach synthetic provenance to another origin's data. The caller's
    transaction is never committed on refusal, so existing data is
    unchanged.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _ensure_no_fixture_conflicts(session: Session, data: dict, origin: str) -> None:
    """Pre-flight: every record matched by a fixture reference must already
    be synthetic (or absent). Any non-synthetic collision refuses the whole
    seed run before a single row is mutated."""
    org_refs = [item["id"] for item in data["organizations"]]
    user_refs = [item["user_id"] for item in data["memberships"]]
    org_ids_by_ref = {
        row.ref: row.id
        for row in session.scalars(select(Organization).where(Organization.ref.in_(org_refs)))
    }
    season_ref = data["season"]["id"]

    for model, refs, label in (
        (Organization, org_refs, "organization"),
        (AppUser, user_refs, "user"),
    ):
        row = session.scalar(
            select(model.ref).where(model.ref.in_(refs), model.origin != origin).limit(1)
        )
        if row is not None:
            raise SeedConflict(
                "conflicting_fixture_reference",
                f"Seed refused: fixture {label} reference '{row}' already belongs to a "
                "non-synthetic record; seeding must not relabel or overwrite it.",
            )
    # Field refs are organization-scoped (review-01 Task 4): only a
    # non-synthetic record of the SAME owning organization conflicts. When
    # the owning organization row does not exist yet (fresh database), no
    # field of that organization can exist either — the FK guarantees it.
    for item in data["fields"]:
        owner_org_id = org_ids_by_ref.get(item["owner_org"])
        if owner_org_id is None:
            continue
        row = session.scalar(
            select(Field.id).where(
                Field.ref == item["id"],
                Field.owner_org_id == owner_org_id,
                Field.origin != origin,
            )
        )
        if row is not None:
            raise SeedConflict(
                "conflicting_fixture_reference",
                f"Seed refused: fixture field reference '{item['id']}' already belongs "
                "to a non-synthetic record; seeding must not relabel or overwrite it.",
            )
    season_row = session.scalar(
        select(Season.ref).where(Season.ref == season_ref, Season.origin != origin).limit(1)
    )
    if season_row is not None:
        raise SeedConflict(
            "conflicting_fixture_reference",
            f"Seed refused: fixture season reference '{season_row}' already belongs to a "
            "non-synthetic record; seeding must not relabel or overwrite it.",
        )


def _ensure_no_planner_conflicts(session: Session, origin: str) -> None:
    """Same fail-closed rule for the planner_case resource refs (P02)."""
    farm_a = session.scalar(select(Organization).where(Organization.ref == "FARM_A"))
    if farm_a is None:
        return
    for model, refs, label in (
        (Machine, ["C1"], "machine"),
        (OperatorResource, ["O1"], "operator"),
        (WorkTask, ["F1", "F2"], "task"),
    ):
        row = session.scalar(
            select(model.ref).where(
                model.ref.in_(refs),
                model.org_id == farm_a.id,
                model.origin != origin,
            )
        )
        if row is not None:
            raise SeedConflict(
                "conflicting_fixture_reference",
                f"Seed refused: planner fixture {label} reference '{row}' already belongs "
                "to a non-synthetic record; seeding must not relabel or overwrite it.",
            )


def ensure_reset_allowed(settings, session: Session) -> dict[str, Any]:
    """Guard shared by the API endpoint and the CLI: demo mode + demo-seeded DB.

    Review-02 Task 1 adds the fail-closed mixed-origin rule: reset proceeds
    only on a pure demo database. Relationship-scoped deletions can then
    never touch non-synthetic data, because none exists.
    """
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
    # Fail-closed rule (review-01 Task 5): SYNTHETIC rows and rows created
    # by demo-mode workflows (demo flag) are disposable demo data; anything
    # else — including DERIVED rows created outside demo mode — is genuine
    # data and blocks the reset. Nothing is relabeled to get around this.
    synthetic = DEMO_SEED_ORIGIN.value
    # Identity tables (P01 scope): team workflows add DERIVED records here
    # that the demo flag does not cover — the P01 rule applies unchanged.
    for model in (Organization, AppUser, Membership):
        foreign = session.scalar(select(model.id).where(model.origin != synthetic).limit(1))
        if foreign is not None:
            raise ResetRefused(
                "mixed_origin_database",
                "Demo reset is refused: this database contains non-synthetic records; "
                "reset would not be confined to demo data. Move them elsewhere first.",
            )
    # Twin tables (P02): SYNTHETIC rows and demo-flagged workflow rows are
    # disposable; anything else is genuine data and blocks the reset.
    for model in (
        Season,
        Field,
        FarmProfile,
        Machine,
        OperatorResource,
        ResourceAvailability,
        StorageTransport,
        WorkTask,
        CropReadiness,
        WeatherSignal,
        OperationRule,
        WorkWindowAssessment,
        SignalSourceState,
        BaselineEvaluation,
    ):
        foreign = session.scalar(
            select(model.id).where((model.origin != synthetic) & (~model.demo.is_(True))).limit(1)
        )
        if foreign is not None:
            raise ResetRefused(
                "mixed_origin_database",
                "Demo reset is refused: this database contains non-demo records; "
                "reset would not be confined to demo data. Move them elsewhere first.",
            )
    return marker


def reset_demo_database(session: Session, repo_root: Path) -> dict[str, Any]:
    """Delete only the SYNTHETIC demo rows and reseed; caller runs the guards.

    Review-02 Task 1: `ensure_reset_allowed` refuses any mixed-origin
    database up front (fail closed), so by the time this runs the database
    is pure demo data — the relationship-scoped deletions below therefore
    provably touch synthetic rows only. The scoping stays as defense in
    depth. The system seed marker is rewritten by seeding.
    """
    synthetic = DEMO_SEED_ORIGIN.value
    org_ids = list(session.scalars(select(Organization.id).where(Organization.origin == synthetic)))
    user_ids = list(session.scalars(select(AppUser.id).where(AppUser.origin == synthetic)))

    def _delete(model, *conditions) -> None:
        for row in session.scalars(select(model).where(*conditions)):
            session.delete(row)

    # Demo import markers are part of the disposable demo state — clearing
    # them lets the same synthetic import be demonstrated again after reset.
    for state in session.scalars(select(SystemState).where(SystemState.key.like("farm_import:%"))):
        session.delete(state)
    # Children first (FK order); governance tables scoped to demo rows.
    _delete(DomainEvent, DomainEvent.org_id.in_(org_ids))
    _delete(DataRequest, DataRequest.org_id.in_(org_ids))
    _delete(AuditEvent, AuditEvent.org_id.in_(org_ids))
    _delete(
        ConsentGrant,
        (ConsentGrant.owner_org_id.in_(org_ids)) | (ConsentGrant.recipient_org_id.in_(org_ids)),
    )
    _delete(
        AuthSession,
        (AuthSession.active_org_id.in_(org_ids)) | (AuthSession.user_id.in_(user_ids)),
    )
    # P02 twin rows: field children first, then org-scoped resources.
    # P03 signal rows: window assessments reference fields, so they are
    # removed before the fields themselves (FK order).
    _delete(WorkWindowAssessment, WorkWindowAssessment.org_id.in_(org_ids))
    _delete(BaselineEvaluation, BaselineEvaluation.org_id.in_(org_ids))
    _delete(OperationRule, OperationRule.org_id.in_(org_ids))
    _delete(SignalSourceState, SignalSourceState.org_id.in_(org_ids))
    _delete(WeatherSignal, WeatherSignal.org_id.in_(org_ids))
    _delete(CropReadiness, CropReadiness.org_id.in_(org_ids))
    _delete(WorkTask, WorkTask.org_id.in_(org_ids))
    _delete(ResourceAvailability, ResourceAvailability.org_id.in_(org_ids))
    _delete(Machine, Machine.org_id.in_(org_ids))
    _delete(OperatorResource, OperatorResource.org_id.in_(org_ids))
    _delete(StorageTransport, StorageTransport.org_id.in_(org_ids))
    _delete(FarmProfile, FarmProfile.org_id.in_(org_ids))
    _delete(Field, Field.owner_org_id.in_(org_ids))
    _delete(
        Membership,
        (Membership.org_id.in_(org_ids)) | (Membership.user_id.in_(user_ids)),
    )
    # Seasons last of the twin rows (fields reference them): synthetic plus
    # demo-flagged workflow seasons are both disposable (review-02 Task 2).
    # The guard above has already refused any season that is neither.
    _delete(Season, (Season.origin == synthetic) | (Season.demo.is_(True)))
    _delete(AppUser, AppUser.id.in_(user_ids))
    _delete(Organization, Organization.id.in_(org_ids))
    session.flush()
    counts = seed_database(session, repo_root)
    marker = read_seed_marker(session) or {}
    return {"reset_at": marker.get("seeded_at"), "counts": counts}
