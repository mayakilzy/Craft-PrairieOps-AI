# Live project state

**Package version:** 0.1.0 (implementation)
**Active phase:** P01 — Identity and governance (in development on branch `p01-governance`)
**Status:** P00 APPROVED — baseline on `main`; P01 in progress
**Last approved phase:** P00 (approved by Ayman, owner, 2026-12-22 — see PROGRESS.json)
**Last verified code commit:** 35b14d5 (P00 baseline; verify: `python scripts/verify_phase.py P00`, 42/42 tests)
**Next:** P01 implementation → phase report → owner approval before P02

## Repository & delivery protocol

Authoritative application repository: https://github.com/mayakilzy/Craft-PrairieOps-AI.git
(`main` = approved baseline; each phase develops on `pNN-…` branch, merges only after owner
approval). Evidence lives in https://github.com/mayakilzy/repo-info under
`Craft-PrairieOps-AI/<PNN>/`. Full protocol in AGENTS.md.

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
