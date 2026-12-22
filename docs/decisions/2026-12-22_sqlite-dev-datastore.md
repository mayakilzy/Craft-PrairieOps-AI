# Decision note — SQLite as the P00 dev/demo datastore

Date/phase: 2026-12-22 / P00
Decision: Use SQLite (via SQLAlchemy 2.x ORM + Alembic migrations) as the primary datastore for the isolated dev/demo environment. Keep PostgreSQL + PostGIS as the documented target for later deployment; all persistence code goes through SQLAlchemy models/migrations only, with no SQLite-specific SQL.

Reason / evidence: The implementation environment has no PostgreSQL server, no package installation rights, and the sandbox recycles processes between sessions while preserving files. SQLite is a single durable file that survives process restart (required by P00-T03), needs no service management, and keeps the documented fresh-clone setup to `pip install + migrate + seed`. The recommended stack in specs/ARCHITECTURE.md §1 explicitly allows an equivalent stack decision recorded at P00.

PostGIS is not needed until spatial validation/queries arrive (P02); storing GeoJSON text in P00 is explicitly permitted by specs/ARCHITECTURE.md §1. P02 will either activate PostGIS in environments that provide PostgreSQL or implement local GeoJSON processing, with its own decision note if it stays local.

Implication for /ready: SQLite silently creates a missing file, so the readiness probe opens the database read-only (`mode=ro`) and verifies the applied Alembic revision matches head and that the schema exists. A stopped/removed/empty database therefore yields a truthful not-ready (P00-T02), never a false green.

Alternatives considered (one line): Docker Compose PostgreSQL — unavailable in this sandbox (no docker daemon); file-based SQL through raw sqlite3 — loses migrations and portability to PostgreSQL.

Affected contracts/tests: none (connection layer only). P00-T02/T03 acceptance tests cover the behavior.
Owner approval required? No — an equivalent-stack choice explicitly delegated to the implementing engineer by specs/ARCHITECTURE.md §1; recorded for review.
