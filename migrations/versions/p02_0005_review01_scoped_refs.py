"""P02 review-01 — organization-scoped references and demo workflow flag.

User-defined operational references (seasons, fields, machines, operators,
work tasks, storage/transport) become unique per owning organization
instead of globally unique: two farms may each have their own machine
"M1". Internal ids remain UUIDs. The shared synthetic season (org_id NULL)
keeps working: SQLite unique indexes treat NULL org ids as distinct, and
the API explicitly refuses a new ref colliding with a shared season.

Every twin row also gains a `demo` flag: rows created by demo-mode
workflows carry demo=True so the reset guard can tell disposable demo
data (SYNTHETIC or DERIVED+demo) from genuine non-demo data (anything
else) without relabeling anything. Existing rows are backfilled:
fixture-seeded rows (origin SYNTHETIC) are demo data.
"""

import sqlalchemy as sa
from alembic import op

revision: str = "p02_0005"
down_revision: str | None = "p02_0004"

_TWIN_TABLES = (
    "farm_profiles",
    "seasons",
    "fields",
    "crop_readiness",
    "machines",
    "operator_resources",
    "resource_availabilities",
    "storage_transport",
    "work_tasks",
)


def upgrade() -> None:
    # 1) demo flag on every twin table (default: not demo — fail closed for
    #    rows whose provenance a migration cannot know).
    for table in _TWIN_TABLES:
        with op.batch_alter_table(table) as batch:
            batch.add_column(
                sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.false())
            )
        # Fixture-seeded rows are demo data.
        op.execute(f"UPDATE {table} SET demo = 1 WHERE origin = 'SYNTHETIC'")

    # 2) Organization-scoped reference uniqueness.
    op.drop_index("ix_fields_ref", table_name="fields")
    op.create_index("ix_fields_org_ref", "fields", ["owner_org_id", "ref"], unique=True)
    op.drop_index("ix_machines_ref", table_name="machines")
    op.create_index("ix_machines_org_ref", "machines", ["org_id", "ref"], unique=True)
    op.drop_index("ix_operator_resources_ref", table_name="operator_resources")
    op.create_index(
        "ix_operator_resources_org_ref",
        "operator_resources",
        ["org_id", "ref"],
        unique=True,
    )
    op.drop_index("ix_storage_transport_ref", table_name="storage_transport")
    op.create_index(
        "ix_storage_transport_org_ref",
        "storage_transport",
        ["org_id", "ref"],
        unique=True,
    )
    op.drop_index("ix_seasons_ref", table_name="seasons")
    op.create_index("ix_seasons_org_ref", "seasons", ["org_id", "ref"], unique=True)
    op.create_index("ix_work_tasks_org_ref", "work_tasks", ["org_id", "ref"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_work_tasks_org_ref", table_name="work_tasks")
    op.drop_index("ix_seasons_org_ref", table_name="seasons")
    op.create_index("ix_seasons_ref", "seasons", ["ref"], unique=True)
    op.drop_index("ix_storage_transport_org_ref", table_name="storage_transport")
    op.create_index("ix_storage_transport_ref", "storage_transport", ["ref"], unique=True)
    op.drop_index("ix_operator_resources_org_ref", table_name="operator_resources")
    op.create_index("ix_operator_resources_ref", "operator_resources", ["ref"], unique=True)
    op.drop_index("ix_machines_org_ref", table_name="machines")
    op.create_index("ix_machines_ref", "machines", ["ref"], unique=True)
    op.drop_index("ix_fields_org_ref", table_name="fields")
    op.create_index("ix_fields_ref", "fields", ["ref"], unique=True)
    for table in _TWIN_TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_column("demo")
