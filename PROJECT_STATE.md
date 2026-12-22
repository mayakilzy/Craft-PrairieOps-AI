# Live project state

**Package version:** 0.1.0 (implementation)
**Active phase:** P01 — Identity and governance (READY_FOR_REVIEW on branch `p01-governance`)
**Status:** P00 APPROVED (baseline on `main` = 75b6247, published on GitHub); P01 awaiting owner review
**Last approved phase:** P00 (approved by Ayman, owner, 2026-12-22 — see PROGRESS.json)
**P01 verification:** `python scripts/verify_phase.py P01` → exit 0, 7/7 steps, **130 tests passed**, acceptance 35/35 PASS
**Next:** owner reviews P01 report → approval → merge `p01-governance` into `main` → P02 (farm digital twin)

## Repository & delivery protocol

Authoritative application repository: https://github.com/mayakilzy/Craft-PrairieOps-AI.git
(`main` = approved baseline = P00 at 75b6247, verified by fresh clone 2026-12-22; each phase
develops on a `pNN-…` branch and merges only after owner approval). Evidence lives in
https://github.com/mayakilzy/repo-info under `Craft-PrairieOps-AI/<PNN>/`. Full protocol in
AGENTS.md.

## Current artifact / code

Implementation workspace: FastAPI backend + Alembic + SQLite demo DB, React/Vite/TS shell
with sign-in and governance UI. P01 adds: server-side session auth (scrypt, HttpOnly cookie,
CSRF double-submit, expiry/logout), role/permission matrix, tenant-scoped farm endpoints
with proven cross-tenant deny, consent lifecycle (create/list/revoke/received, sanitized
scoped projection, expiry via demo clock, version conflicts, idempotency keys), team
management (org-type roles, no self-promotion), org-scoped audit trail, PENDING data
requests, and demo isolation (persona login + demo routes disabled outside demo mode).
130 passing tests (25 unit, 86 integration, 19 UI). Master plan preserved unchanged.

## Decisions in force

- One modular product, three portals, one shared AI/domain core (from Master Plan).
- SQLite for the isolated dev/demo datastore via SQLAlchemy/Alembic (no PostgreSQL in the
  implementation environment); PostgreSQL/PostGIS remains the deployment path — see
  docs/decisions/2026-12-22_sqlite-dev-datastore.md.
- GeoJSON stored as text; spatial validation/query is P02 work.
- Auth for the demo scope: local scrypt credentials + server-side sessions (no external
  identity provider; a configured IdP remains the production path). Demo personas are
  SYNTHETIC and cannot sign in outside demo mode.
- All time decisions (session expiry, consent expiry) go through the injectable clock;
  the demo clock endpoint is demo-mode-only test tooling.
- Demo reset confined to DEMO_MODE + demo-seeded databases (tested refusal paths).
- Pinned dependencies; ruff/ESLint/tsc checks; no-network tests.

## Latest validation

- `python scripts/verify_phase.py P01` → exit 0, 7/7 steps (backend lint/format,
  web typecheck/lint/build, tests, acceptance), **130 tests passed**.
- `bash scripts/acceptance_p01.sh` → 35/35 PASS against a live server (T01–T06),
  output saved at docs/reports/assets_p01/acceptance_output.txt.
- P00 regression stays green (same suite is cumulative; ready revision now p01_0002).
- Evidence: docs/reports/P01_2026-12-22.md, screenshots in docs/reports/assets_p01/.

## Known blockers / honest limits

- No rate limiting on login in the demo (documented; production path would add it).
- Team role changes are possible via API and the governance UI select; disabling
  membership blocks sign-in (by design, tested).
- Audit events do not include a retention policy yet (P09+ scope).
- No field data, live OEM access, production agronomy calibration or partners assumed.

## Navigation

See ROADMAP.md in master-plan/, MODULE_MAP.md, PROGRESS.json, and phase reports under
docs/reports/. After each phase, replace this handoff with a compact factual summary.
