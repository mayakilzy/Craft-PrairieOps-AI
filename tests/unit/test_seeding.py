"""Unit tests: deterministic ids and seed fixture validation (no HTTP)."""

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from api.app.db import create_session_factory
from api.app.ids import demo_uuid
from api.app.modules.demo import seeding
from api.app.modules.farm.models import Field
from api.app.modules.governance.models import AppUser, Membership, Organization
from api.app.modules.system.models import SystemState
from api.app.paths import repo_root

REAL_FIXTURE = Path("master-plan") / "fixtures" / "seed_scenario.json"


def test_demo_uuid_is_deterministic_and_scoped():
    a = demo_uuid("field", "F1")
    assert a == demo_uuid("field", "F1")
    assert a != demo_uuid("org", "F1")
    assert a != demo_uuid("field", "F2")


def test_load_fixture_reads_master_plan_fixture():
    data = seeding.load_fixture(Path("."))
    assert data["schema_version"] == 1
    assert data["origin"] == "SYNTHETIC"
    assert len(data["organizations"]) == 6
    assert len(data["memberships"]) == 12
    assert len(data["fields"]) == 3


def write_tampered_fixture(tmp_path: Path, mutate) -> Path:
    """Write a mutated fixture under tmp_path/master-plan/fixtures/…"""
    data = json.loads(REAL_FIXTURE.read_text())
    mutate(data)
    fixture = tmp_path / "master-plan" / "fixtures" / "seed_scenario.json"
    fixture.parent.mkdir(parents=True)
    fixture.write_text(json.dumps(data))
    return tmp_path


def test_load_fixture_rejects_bad_schema_version(tmp_path):
    root = write_tampered_fixture(tmp_path, lambda d: d.update(schema_version=99))
    with pytest.raises(ValueError, match="schema_version"):
        seeding.load_fixture(root)


def test_load_fixture_rejects_non_synthetic_origin(tmp_path):
    root = write_tampered_fixture(tmp_path, lambda d: d.update(origin="PUBLIC"))
    with pytest.raises(ValueError, match="SYNTHETIC"):
        seeding.load_fixture(root)


def test_load_fixture_rejects_unknown_org(tmp_path):
    root = write_tampered_fixture(tmp_path, lambda d: d["memberships"][0].update(org="GHOST_ORG"))
    with pytest.raises(ValueError, match="unknown org GHOST_ORG"):
        seeding.load_fixture(root)


def test_load_fixture_rejects_negative_area(tmp_path):
    root = write_tampered_fixture(tmp_path, lambda d: d["fields"][0].update(declared_area_ac=-5))
    with pytest.raises(ValueError, match="negative declared area"):
        seeding.load_fixture(root)


def test_load_fixture_rejects_invalid_geometry(tmp_path):
    root = write_tampered_fixture(
        tmp_path, lambda d: d["fields"][0].update(geometry={"type": "Point"})
    )
    with pytest.raises(ValueError, match="invalid GeoJSON"):
        seeding.load_fixture(root)


def test_seed_creates_expected_records(seeded_db):
    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        orgs = session.scalars(select(Organization)).all()
        users = session.scalars(select(AppUser)).all()
        memberships = session.scalars(select(Membership)).all()
        fields = session.scalars(select(Field)).all()
        marker = json.loads(session.get(SystemState, seeding.SEED_STATE_KEY).value_json)

    assert len(orgs) == 6
    assert len(users) == 12
    assert len(memberships) == 12
    assert len(fields) == 3

    farm_a = next(o for o in orgs if o.ref == "FARM_A")
    assert farm_a.org_type == "FARM"
    assert farm_a.display_name == "Prairie Demo Farm A"
    assert farm_a.origin == "SYNTHETIC"
    assert farm_a.demo_mode is True

    f1 = next(f for f in fields if f.ref == "F1")
    assert f1.name == "North Demo Field"
    assert f1.crop_code == "WHEAT"
    assert float(f1.declared_area_ac) == 80.0
    assert json.loads(f1.geometry_json)["type"] == "Polygon"
    assert f1.source_ref == "master-plan/fixtures/seed_scenario.json"

    assert marker["demo"] is True
    assert marker["counts"]["fields"] == 3
    assert len(marker["fixture_sha256"]) == 64


def test_seed_is_idempotent(seeded_db):
    """P00-T03: re-running the seed must not duplicate rows."""
    query = select(Field).order_by(Field.ref)
    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        before = [f.id for f in session.scalars(query)]
        counts_1 = seeding.seed_database(session, repo_root())
        session.commit()
        after = [f.id for f in session.scalars(query)]
        counts_2 = seeding.seed_database(session, repo_root())
        session.commit()
        final = [f.id for f in session.scalars(query)]

    assert counts_1 == counts_2
    assert before == after == final
    assert len(final) == 3


def test_seed_creates_planner_resources_for_farm_a(seeded_db):
    """P02: planner_case.json resources become scoped twin records with
    availability intervals and task windows derived from fixture slots."""
    from api.app.modules.farm.models import (
        FarmProfile,
        Machine,
        OperatorResource,
        ResourceAvailability,
        WorkTask,
    )

    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        farm_a = session.scalar(select(Organization).where(Organization.ref == "FARM_A"))
        machines = list(session.scalars(select(Machine)))
        operators = list(session.scalars(select(OperatorResource)))
        availabilities = list(session.scalars(select(ResourceAvailability)))
        tasks = list(session.scalars(select(WorkTask)))
        profiles = list(session.scalars(select(FarmProfile)))

        assert [m.ref for m in machines] == ["C1"]
        assert [m.org_id for m in machines] == [farm_a.id]
        assert machines[0].rate_ac_per_h == 40
        assert json.loads(machines[0].capabilities_json) == ["HARVEST"]
        assert machines[0].origin == "SYNTHETIC"

        assert [o.ref for o in operators] == ["O1"]
        assert operators[0].max_scheduled_hours == 4

        # Availability intervals derived from slot indexes 0..3 of the
        # fixture horizon 2027-09-15T14:00Z, 60-minute slots.
        assert len(availabilities) == 2
        for row in availabilities:
            assert row.start_at.isoformat().startswith("2027-09-15T14:00")
            assert row.end_at.isoformat().startswith("2027-09-15T18:00")
            assert row.status == "AVAILABLE"
            assert row.source == "FIXTURE"

        # Tasks: windows derived from each task's eligible slots.
        by_ref = {t.ref: t for t in tasks}
        assert set(by_ref) == {"F1", "F2"}
        assert by_ref["F1"].window_end_at.isoformat().startswith("2027-09-15T16:00")
        assert by_ref["F2"].window_end_at.isoformat().startswith("2027-09-15T18:00")
        for task in tasks:
            assert task.org_id == farm_a.id
            assert float(task.remaining_area_ac) == 80.0
            assert task.readiness == "READY"
            assert task.status == "PENDING"
            assert task.source_ref == "master-plan/fixtures/planner_case.json"

        # Farm profiles for every org that owns fields:
        assert {p.org_id for p in profiles} == {
            o.id for o in session.scalars(select(Organization)) if o.ref in {"FARM_A", "FARM_B"}
        }
        profile = next(p for p in profiles if p.org_id == farm_a.id)
        assert profile.timezone == "America/Regina"
        assert profile.area_unit == "ac"


def test_seed_computes_field_area_discrepancies(seeded_db):
    """The fixture geometry deliberately diverges from the declared acreage;
    seeding keeps both values and marks the comparison (ENGINES §1)."""
    factory = create_session_factory(database_url=seeded_db)
    with factory() as session:
        f1 = session.scalar(select(Field).where(Field.ref == "F1"))
        assert float(f1.declared_area_ac) == 80.0
        assert 90.0 < float(f1.computed_area_ac) < 100.0
        assert f1.area_comparison == "REVIEW_REQUIRED"
        assert f1.state == "ACTIVE"
