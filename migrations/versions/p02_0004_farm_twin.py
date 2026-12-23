"""P02 — farm digital twin tables.

New tables: farm_profiles, crop_readiness, machines, operator_resources,
resource_availabilities, storage_transport, work_tasks, domain_events.
Altered: seasons gain org scoping and a crop window; fields gain the
computed acreage kept separate from the declared value, the comparison
status, lifecycle state and state_version (CONTRACTS §1–2, ENGINES §1).

Existing seeded fields are backfilled by running the same geo engine the
API uses — declared and computed acreage stay separate columns, and the
comparison status records WITHIN_TOLERANCE / REVIEW_REQUIRED explicitly.
"""

import json

import sqlalchemy as sa
from alembic import op

revision: str = "p02_0004"
down_revision: str | None = "p01_0003"


def upgrade() -> None:
    op.create_table(
        "farm_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("region_id", sa.String(64), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=True),
        sa.Column("area_unit", sa.String(8), nullable=False, server_default="ac"),
        sa.Column("origin", sa.String(16), nullable=False, server_default="SYNTHETIC"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_farm_profiles_org_id", "farm_profiles", ["org_id"], unique=True)

    with op.batch_alter_table("seasons") as batch:
        batch.add_column(sa.Column("org_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("start_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("end_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_seasons_org_id", "seasons", ["org_id"])

    with op.batch_alter_table("fields") as batch:
        batch.add_column(sa.Column("computed_area_ac", sa.Numeric(10, 2), nullable=True))
        batch.add_column(
            sa.Column(
                "area_comparison", sa.String(32), nullable=False, server_default="DECLARED_ONLY"
            )
        )
        batch.add_column(sa.Column("state", sa.String(16), nullable=False, server_default="ACTIVE"))
        batch.add_column(
            sa.Column("state_version", sa.Integer(), nullable=False, server_default="1")
        )

    op.create_table(
        "crop_readiness",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("field_id", sa.String(36), sa.ForeignKey("fields.id"), nullable=False),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("moisture_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "confirmed_by_user_id", sa.String(36), sa.ForeignKey("app_users.id"), nullable=False
        ),
        sa.Column("source", sa.String(32), nullable=False, server_default="USER_CONFIRMED"),
        sa.Column("origin", sa.String(16), nullable=False, server_default="DERIVED"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_crop_readiness_field_id", "crop_readiness", ["field_id"])
    op.create_index("ix_crop_readiness_org_id", "crop_readiness", ["org_id"])

    op.create_table(
        "machines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("equipment_type", sa.String(64), nullable=False),
        sa.Column("capabilities_json", sa.Text(), nullable=False),
        sa.Column("rate_ac_per_h", sa.Numeric(10, 2), nullable=False),
        sa.Column("rate_unit", sa.String(16), nullable=False, server_default="ac/h"),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("origin", sa.String(16), nullable=False, server_default="SYNTHETIC"),
        sa.Column("source_ref", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_machines_org_id", "machines", ["org_id"])
    op.create_index("ix_machines_ref", "machines", ["ref"], unique=True)

    op.create_table(
        "operator_resources",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("capabilities_json", sa.Text(), nullable=False),
        sa.Column("max_scheduled_hours", sa.Numeric(6, 2), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("origin", sa.String(16), nullable=False, server_default="SYNTHETIC"),
        sa.Column("source_ref", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_operator_resources_org_id", "operator_resources", ["org_id"])
    op.create_index("ix_operator_resources_ref", "operator_resources", ["ref"], unique=True)

    op.create_table(
        "resource_availabilities",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("resource_type", sa.String(16), nullable=False),
        sa.Column("resource_ref", sa.String(64), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="AVAILABLE"),
        sa.Column("cause", sa.String(200), nullable=True),
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("source", sa.String(32), nullable=False, server_default="USER_ENTERED"),
        sa.Column("origin", sa.String(16), nullable=False, server_default="DERIVED"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_resource_availabilities_org_id", "resource_availabilities", ["org_id"])

    op.create_table(
        "storage_transport",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("capacity_tonnes", sa.Numeric(10, 2), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("assumptions", sa.Text(), nullable=True),
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("origin", sa.String(16), nullable=False, server_default="SYNTHETIC"),
        sa.Column("source_ref", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_storage_transport_org_id", "storage_transport", ["org_id"])
    op.create_index("ix_storage_transport_ref", "storage_transport", ["ref"], unique=True)

    op.create_table(
        "work_tasks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("field_id", sa.String(36), sa.ForeignKey("fields.id"), nullable=False),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("operation", sa.String(32), nullable=False, server_default="HARVEST"),
        sa.Column("required_area_ac", sa.Numeric(10, 2), nullable=False),
        sa.Column("remaining_area_ac", sa.Numeric(10, 2), nullable=False),
        sa.Column("readiness", sa.String(16), nullable=False, server_default="UNKNOWN"),
        sa.Column("window_start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("window_end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("required_capability", sa.String(32), nullable=False, server_default="HARVEST"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("origin", sa.String(16), nullable=False, server_default="SYNTHETIC"),
        sa.Column("source_ref", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_work_tasks_org_id", "work_tasks", ["org_id"])
    op.create_index("ix_work_tasks_field_id", "work_tasks", ["field_id"])
    op.create_index("ix_work_tasks_ref", "work_tasks", ["ref"])

    op.create_table(
        "domain_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("org_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("correlation_id", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(32), nullable=False),
        sa.Column("resource_ref", sa.String(64), nullable=False),
        sa.Column("resource_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("origin", sa.String(16), nullable=False, server_default="SYNTHETIC"),
    )
    op.create_index("ix_domain_events_event_type", "domain_events", ["event_type"])
    op.create_index("ix_domain_events_org_id", "domain_events", ["org_id"])
    op.create_index("ix_domain_events_occurred_at", "domain_events", ["occurred_at"])

    # Backfill computed acreage for existing fields with the same geo engine
    # the API uses; declared values are never overwritten (ENGINES §1).
    from api.app.modules.farm.geo import compare_area, validate_geometry

    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, declared_area_ac, geometry_json FROM fields")
    ).fetchall()
    for row in rows:
        try:
            geometry = json.loads(row.geometry_json)
        except (ValueError, TypeError):
            continue
        result = validate_geometry(geometry)
        if not result.valid or result.computed_area_ac is None:
            continue
        comparison = compare_area(float(row.declared_area_ac), result.computed_area_ac)
        conn.execute(
            sa.text(
                "UPDATE fields SET computed_area_ac = :computed, "
                "area_comparison = :cmp WHERE id = :id"
            ),
            {
                "computed": result.computed_area_ac,
                "cmp": comparison["status"],
                "id": row.id,
            },
        )


def downgrade() -> None:
    op.drop_table("domain_events")
    op.drop_index("ix_work_tasks_ref", table_name="work_tasks")
    op.drop_index("ix_work_tasks_field_id", table_name="work_tasks")
    op.drop_index("ix_work_tasks_org_id", table_name="work_tasks")
    op.drop_table("work_tasks")
    op.drop_index("ix_storage_transport_ref", table_name="storage_transport")
    op.drop_index("ix_storage_transport_org_id", table_name="storage_transport")
    op.drop_table("storage_transport")
    op.drop_index("ix_resource_availabilities_org_id", table_name="resource_availabilities")
    op.drop_table("resource_availabilities")
    op.drop_index("ix_operator_resources_ref", table_name="operator_resources")
    op.drop_index("ix_operator_resources_org_id", table_name="operator_resources")
    op.drop_table("operator_resources")
    op.drop_index("ix_machines_ref", table_name="machines")
    op.drop_index("ix_machines_org_id", table_name="machines")
    op.drop_table("machines")
    op.drop_index("ix_crop_readiness_org_id", table_name="crop_readiness")
    op.drop_index("ix_crop_readiness_field_id", table_name="crop_readiness")
    op.drop_table("crop_readiness")
    with op.batch_alter_table("fields") as batch:
        batch.drop_column("state_version")
        batch.drop_column("state")
        batch.drop_column("area_comparison")
        batch.drop_column("computed_area_ac")
    op.drop_index("ix_seasons_org_id", table_name="seasons")
    with op.batch_alter_table("seasons") as batch:
        batch.drop_column("end_at")
        batch.drop_column("start_at")
        batch.drop_column("org_id")
    op.drop_index("ix_farm_profiles_org_id", table_name="farm_profiles")
    op.drop_table("farm_profiles")
