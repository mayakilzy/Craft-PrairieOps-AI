# Live project state

**Package version:** 0.1.0 (implementation)
**Active phase:** P00 — Foundation and walking skeleton
**Status:** READY_FOR_REVIEW (awaiting owner approval; do not start P01)
**Last approved phase:** none
**Last verified code commit:** see docs/reports/P00_2026-12-22.md §4 (first implementation commit series)
**Next:** owner reviews P00 report → approval → P01 (identity, governance, consent)

## Current artifact / code

Implementation workspace (this repository): FastAPI backend + Alembic + SQLite demo DB,
React/Vite/TS shell, 42 passing tests, phase verification command, master-plan preserved
under `master-plan/`. The GitHub specification package was not modified.

## Decisions in force

- One modular product, three portals, one shared AI/domain core (from Master Plan).
- SQLite for the isolated dev/demo datastore via SQLAlchemy/Alembic (no PostgreSQL in the
  implementation environment); PostgreSQL/PostGIS remains the deployment path — see
  docs/decisions/2026-12-22_sqlite-dev-datastore.md.
- GeoJSON stored as text in P00; spatial validation/query is P02 work.
- Demo persona selector is explicitly non-production until P01 (no authentication in P00).
- Demo reset confined to DEMO_MODE + demo-seeded databases (tested refusal paths).
- Pinned dependencies; ruff/ESLint/tsc checks; no-network tests.

## Latest validation

- `python scripts/verify_phase.py P00` → exit 0, 6/6 steps, **42 tests passed** (29
  unit+integration, 13 UI smoke at desktop+mobile), ruff/eslint/tsc/vite clean.
- Controlled failing test → verify exit 1; restored → exit 0 (P00-T05).
- `bash scripts/acceptance_p00.sh` → ALL PASS (T01–T03, T06), output saved at
  docs/reports/assets_p00/acceptance_output.txt.
- Evidence: docs/reports/P00_2026-12-22.md, screenshots in docs/reports/assets_p00/.

## Known blockers

None for the demo phases. No field data, live OEM access, production agronomy
calibration or partners assumed (unchanged from the master plan).

## Navigation

See ROADMAP.md in master-plan/, MODULE_MAP.md, PROGRESS.json, and phase reports under
docs/reports/. After each phase, replace this handoff with a compact factual summary.
