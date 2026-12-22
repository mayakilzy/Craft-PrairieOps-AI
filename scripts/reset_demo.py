#!/usr/bin/env python3
"""Reset the isolated demo database back to the seeded state (guarded).

Refused unless PRAIRIEOPS_DEMO_MODE is enabled AND the database is marked as
a demo-seeded database (P00-T06). Never use against a production database.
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
    ResetRefused,
    ensure_reset_allowed,
    reset_demo_database,
)
from api.app.paths import repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", help="Override PRAIRIEOPS_DATABASE_URL.")
    args = parser.parse_args()

    settings = Settings(database_url=args.db) if args.db else Settings()
    engine = create_engine_for(settings.database_url)
    factory = create_session_factory(engine=engine)

    try:
        with factory() as session:
            marker = ensure_reset_allowed(settings, session)
            result = reset_demo_database(session, repo_root())
            session.commit()
    except ResetRefused as exc:
        print(f"reset refused ({exc.code}): {exc.message}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"reset failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps({"status": "reset", "previous_seed": marker, "result": result}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
