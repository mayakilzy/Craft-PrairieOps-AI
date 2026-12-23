#!/usr/bin/env python3
"""Seed the isolated demo database from master-plan/fixtures/seed_scenario.json.

Idempotent: fixture refs map to stable UUIDs, so re-running never duplicates
rows (P00-T03). Run migrations first (`alembic upgrade head`).
"""

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from api.app.config import Settings
from api.app.db import create_engine_for, create_session_factory
from api.app.modules.demo.seeding import (
    SeedConflict,
    read_seed_marker,
    seed_database,
)
from api.app.paths import repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        help="Override PRAIRIEOPS_DATABASE_URL (default: settings/env value).",
    )
    args = parser.parse_args()

    settings = Settings(database_url=args.db) if args.db else Settings()
    engine = create_engine_for(settings.database_url)
    factory = create_session_factory(engine=engine)

    try:
        with factory() as session:
            counts = seed_database(session, repo_root())
            session.commit()
            marker = read_seed_marker(session)
    except SeedConflict as exc:
        # Fail-closed refusal (review-02 Task 1): existing data untouched.
        print(f"seed refused ({exc.code}): {exc.message}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"seed failed: {exc}", file=sys.stderr)
        print(
            "hint: did you run `alembic upgrade head` against this database first?",
            file=sys.stderr,
        )
        return 1

    print(json.dumps({"seeded": counts, "seeded_at": marker["seeded_at"]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
