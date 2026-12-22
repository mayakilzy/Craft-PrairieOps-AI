# MODULE_MAP.md — Craft PrairieOps AI

Short navigation map of the implementation. One entry per module: purpose,
entrypoints, owned models, tests, dependencies. Update the relevant entry
only, after each phase (specs/ARCHITECTURE.md §8).

| Module | Purpose | Entrypoints | Owns | Tests | Depends on |
|---|---|---|---|---|---|
| `api/app/main.py` | FastAPI app factory: settings, logging, CORS, error envelope, `/api/v1` routers, static SPA serving | `create_app`, `app` (uvicorn: `api.app.main:app`) | middleware wiring only | tests/integration/* | config, db, errors, logging_setup, modules |
| `api/app/config.py` | Environment settings (`PRAIRIEOPS_*`), demo-mode gate, CORS origins | `Settings`, `get_settings` | settings model | tests/integration/test_demo_endpoints.py (demo_mode off) | — |
| `api/app/db.py` | Engine/session factory, `Base`, timestamps mixin, read-only probe (truthful readiness) | `create_engine_for`, `create_session_factory`, `read_only_probe`, `Base`, `TimestampMixin` | no tables | tests/integration/test_system_endpoints.py | sqlalchemy |
| `api/app/errors.py` | Structured error envelope `{error:{code,message,details,correlation_id}}` + handlers | `ApiError`, `install_error_handlers` | error contract | tests/integration/test_system_endpoints.py | logging_setup |
| `api/app/logging_setup.py` | JSON logs with per-request correlation id, access log | `configure_logging`, `RequestLoggingMiddleware` | — | tests/integration/test_system_endpoints.py (X-Request-ID echo) | — |
| `api/app/ids.py` | Deterministic UUIDs for fixture refs (idempotent seed) | `demo_uuid` | — | tests/unit/test_seeding.py | — |
| `api/app/provenance.py` | DataOrigin vocabulary + demo seed source constants | `DataOrigin` | provenance constants | tests/unit/test_seeding.py | — |
| `api/app/modules/system` | `/health` (process) and `/ready` (DB probe + migration check + seed status); `SystemState` model | router: `GET /api/v1/health`, `GET /api/v1/ready`; models: `SystemState` | system_state table | tests/integration/test_system_endpoints.py | db, errors, paths, alembic scripts, demo.seeding (read marker) |
| `api/app/modules/demo` | Demo personas, demo status, guarded demo-only reset, idempotent seeding from fixture | router: `GET /api/v1/demo/personas`, `GET /api/v1/demo/status`, `POST /api/v1/demo/reset`; seeding: `seed_database`, `reset_demo_database`, `ensure_reset_allowed`, `load_fixture` | seeding logic + reset guards | tests/unit/test_seeding.py, tests/integration/test_demo_endpoints.py, tests/integration/test_persistence_and_reset.py | governance/farm/system models, ids, provenance, paths |
| `api/app/modules/governance` | Identity primitives (Organization, AppUser, Membership) — data only; real auth/roles in P01 | models: `Organization`, `AppUser`, `Membership` | organizations, app_users, memberships tables | tests/unit/test_seeding.py | db |
| `api/app/modules/farm` | Season/Field records + read-only seeded fields endpoint; digital twin arrives in P02 | router: `GET /api/v1/farm/fields`; models: `Season`, `Field` | seasons, fields tables | tests/integration/test_farm_fields.py | db, errors, provenance, governance models |
| `migrations/` | Alembic forward migrations (`p00_0001` foundation schema) | `alembic upgrade head` (env.py imports app metadata) | schema DDL | every integration test runs migrations | api.app.config, api.app.db |
| `web/` | Responsive React/Vite/TS shell: 3 portals + robotics routes, demo badge, persona selector, API status, shared loading/error/empty states | `web/src/App.tsx`, pages in `web/src/pages/`, shared components in `web/src/components/` | SPA only (no business logic) | tests/ui/test_shell_smoke.py | api (types mirror responses) |
| `scripts/` | setup.sh, dev.sh (run), seed.py, reset_demo.py, verify_phase.py (phase gate command), acceptance_p00.sh, screenshots_p00.py | see each file header | — | verify_phase runs them; CLI behavior covered in tests/integration/test_persistence_and_reset.py | api package |
| `tests/` | Unit (seed logic, ids), integration (API+DB with real migrations), UI smoke (Playwright, desktop+mobile) | pytest from repo root | — | — | api, web/dist (UI only) |
| `docs/` | decisions/, reports/ (phase reports + evidence assets) | — | — | — | — |
| `master-plan/` | Preserved Master Plan v1.0 specification package (specs, phases, fixtures, templates) — reference, do not edit | `master-plan/README.md` | specification | MANIFEST.sha256 verified at P00 | — |

## Phase-to-module history

- **P00 (this phase):** everything above created; skeleton + health/ready + seed + shell + verification.

## Conventions

- API under `/api/v1`; errors always in the envelope from `api/app/errors.py`.
- Seeded demo rows are always `origin=SYNTHETIC` with `source_ref` pointing at the fixture.
- Pinned deps: `api/requirements*.txt`, `web/package.json` + `package-lock.json`.
- Verification: `python scripts/verify_phase.py P00` (cumulative; later phases append steps).
