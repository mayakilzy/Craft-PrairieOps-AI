# Live project state

**Package version:** 0.1.0 (implementation)
**Active phase:** P02 — Farm digital twin (starting on branch `p02-farm-digital-twin` from the approved baseline)
**Status:** P00 APPROVED (baseline 75b6247); **P01 APPROVED** (Ayman, owner, 2026-12-23 — final review of corrective commit `6c98d9e`, branch head `d0ef882`), merged into `main` at `7c3a7deee6e52f170406fdd8753820a036b0e0b2`
**P01 verification on the merged baseline (`main`):** `python scripts/verify_phase.py P01` → exit 0, 7/7 steps, 159 tests passed, acceptance 35/35 PASS (rerun after merge; log in the documentation repository under `Craft-PrairieOps-AI/P01/approval/`)
**Last approved phase:** P01 (approved by Ayman, owner, 2026-12-23 — see PROGRESS.json; approved with two corrective iterations, report docs/reports/P01_REVIEW-02_2026-12-23.md)
**P01 verification (review-02, tested commit 6c98d9e):** `python scripts/verify_phase.py P01` → exit 0, 7/7 steps, **159 tests passed** (25 unit, 114 integration, 20 UI), acceptance 35/35 PASS
**Next:** P02 implementation per master-plan/phases/P02 — no P03 or merge work before the owners review P02

## P01 review-01 corrections (2026-12-23)

All six review tasks fixed on the same branch, no history rewrite:
1. consent idempotency scoped per (owner org, key) with payload-fingerprint 409s, DB-unique backed, org-scoped audit ids (migration p01_0003);
2. demo reset/clock are operator-only (platform admin, CSRF) and reset deletes SYNTHETIC rows only;
3. consent categories enforced in the projection (name only under field_summary), read permissions for both parties, non-party 404;
4. frontend remounts org-scoped routes on org switch/logout, global 401 handling clears protected data;
5. seeding no longer overwrites passwords/roles/active flags (reset remains the separate restore path);
6. SQL-scoped ownership, logout CSRF, demo-session rejection outside demo mode, Secure cookies outside dev.

## P01 review-02 corrections (2026-12-23, final iteration)

Three residual tasks fixed:
1. fail-closed seed/reset: reset refuses mixed-origin databases (API + CLI,
   `mixed_origin_database`); seeding refuses conflicting fixture references
   (`SeedConflict`) and never relabels non-synthetic records; persona helper
   filters non-synthetic organizations from memberships;
2. non-party consent denials are attributed to the owner org (caller's audit is
   identical to the unknown-grant case; owner keeps a redacted probe event);
   received listing omits data_scope for inactive grants; the provider panel
   revalidates status and clears content on denied views;
3. ORM metadata aligned with migration p01_0003 (composite index, no schema
   change); expiry timestamps normalized to real UTC conversion; identical
   retries stay idempotent after expiry; concurrent test requires both
   workers to succeed with the same grant id.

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
159 passing tests (25 unit, 114 integration, 20 UI). Master plan preserved unchanged.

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
  the demo clock endpoint is operator-only (demo mode + platform admin + CSRF).
- Demo reset confined to DEMO_MODE + demo-seeded + non-mixed databases (fails closed on
  any non-synthetic record; the CLI shares the same guards). Seeding refuses conflicting
  fixture references and never relabels other-origin records.
- Pinned dependencies; ruff/ESLint/tsc checks; no-network tests.

## Latest validation

- `python scripts/verify_phase.py P01` → exit 0, 7/7 steps (backend lint/format,
  web typecheck/lint/build, tests, acceptance), **159 tests passed** (25 unit,
  114 integration, 20 UI).
- `bash scripts/acceptance_p01.sh` → 35/35 PASS against a live server (T01–T06),
  output saved at docs/reports/assets_p01/acceptance_output.txt.
- Upgrade path verified on a real p01_0002 database (seeded, with grants) → p01_0003.
- Evidence: docs/reports/P01_2026-12-22.md, docs/reports/P01_REVIEW-01_2026-12-23.md,
  docs/reports/P01_REVIEW-02_2026-12-23.md, screenshots in docs/reports/assets_p01/.

## Known blockers / honest limits

- No rate limiting on login in the demo (documented; production path would add it).
- The demo clock expires its operator's own session when jumped forward; the operator
  re-signs-in to clear it (demo tooling only, documented and tested).
- Audit events do not include a retention policy yet (P09+ scope).
- request_summary/field_summary field split and the PENDING-scope withholding in the
  received listing are documented interpretations — adjustable on reviewer feedback.
- No field data, live OEM access, production agronomy calibration or partners assumed.

## Navigation

See ROADMAP.md in master-plan/, MODULE_MAP.md, PROGRESS.json, and phase reports under
docs/reports/. After each phase, replace this handoff with a compact factual summary.
