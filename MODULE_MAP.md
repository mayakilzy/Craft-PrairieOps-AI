# MODULE_MAP.md — Craft PrairieOps AI

Short navigation map of the implementation. One entry per module: purpose,
entrypoints, owned models, tests, dependencies. Update the relevant entry
only, after each phase (specs/ARCHITECTURE.md §8).

| Module | Purpose | Entrypoints | Owns | Tests | Depends on |
|---|---|---|---|---|---|
| `api/app/main.py` | FastAPI app factory: settings, logging, CORS, error envelope, `/api/v1` routers, static SPA serving | `create_app`, `app` (uvicorn: `api.app.main:app`) | middleware wiring only | tests/integration/* | config, db, errors, logging_setup, modules |
| `api/app/config.py` | Environment settings (`PRAIRIEOPS_*`), demo-mode gate, session TTL, CORS origins | `Settings`, `get_settings` | settings model | tests/integration/test_demo_endpoints.py (demo_mode off) | — |
| `api/app/db.py` | Engine/session factory, `Base`, timestamps mixin, read-only probe (truthful readiness) | `create_engine_for`, `create_session_factory`, `read_only_probe`, `Base`, `TimestampMixin` | no tables | tests/integration/test_system_endpoints.py | sqlalchemy |
| `api/app/clock.py` | Injectable UTC clock: process-global override (demo clock/tests), naive-DB coercion | `utcnow`, `set_now`, `is_injected`, `clear`, `as_utc` | — | tests/unit/test_security_and_permissions.py | — |
| `api/app/security.py` | scrypt password hashing/verification, session + CSRF tokens | `hash_password`, `verify_password`, `new_session_token`, `hash_token`, `new_csrf_token` | — | tests/unit/test_security_and_permissions.py | — |
| `api/app/permissions.py` | Role→permission matrix, org-type role policies (server-side only) | `ROLE_PERMISSIONS`, `ORG_TYPE_ROLES`, `permissions_for_role`, `role_allowed_in_org_type` | permission vocabulary | tests/unit/test_security_and_permissions.py | — |
| `api/app/auth_deps.py` | Session resolution + authorization dependencies (org/role from persisted session, never client claims) | `get_auth_context`, `require_permission`, `check_permission`, `verify_csrf` | — | tests/integration/test_auth_sessions.py, test_tenant_isolation.py | security, governance models, permissions, errors |
| `api/app/errors.py` | Structured error envelope `{error:{code,message,details,correlation_id}}` + handlers | `ApiError`, `install_error_handlers` | error contract | tests/integration/test_system_endpoints.py | logging_setup |
| `api/app/logging_setup.py` | JSON logs with per-request correlation id, access log | `configure_logging`, `RequestLoggingMiddleware` | — | tests/integration/test_system_endpoints.py (X-Request-ID echo) | — |
| `api/app/ids.py` | Deterministic UUIDs for fixture refs (idempotent seed) | `demo_uuid` | — | tests/unit/test_seeding.py | — |
| `api/app/provenance.py` | DataOrigin vocabulary + demo seed source constants | `DataOrigin` | provenance constants | tests/unit/test_seeding.py | — |
| `api/app/modules/system` | `/health` (process) and `/ready` (DB probe + migration check + seed status); `SystemState` model | router: `GET /api/v1/health`, `GET /api/v1/ready`; models: `SystemState` | system_state table | tests/integration/test_system_endpoints.py | db, errors, paths, alembic scripts, demo.seeding (read marker) |
| `api/app/modules/demo` | Demo personas (login helper, SYNTHETIC users+orgs only), demo status, operator-gated demo clock, fail-closed reset (refuses mixed-origin databases), conflict-refusing insert-init seeding that preserves governance changes | router: `GET /api/v1/demo/personas`, `GET|POST /api/v1/demo/clock` (+`DELETE`), `POST /api/v1/demo/reset`; seeding: `seed_database`, `reset_demo_database`, `ensure_reset_allowed`, `SeedConflict` | seeding logic + reset guards | tests/unit/test_seeding.py, tests/integration/test_demo_endpoints.py, test_persistence_and_reset.py, test_seed_preserves_governance.py | governance/farm/system models, security, clock, auth_deps, ids, provenance, paths |
| `api/app/modules/governance` | Identity, sessions, consent lifecycle (org-scoped idempotency resolved before validation, category-enforced projections, owner-attributed denial audits, scope withheld for inactive received grants), team management, audit, data requests (P01 + review-01/02) | auth_router: `POST /auth/login`, `POST /auth/logout` (CSRF), `GET /auth/me`, `POST /auth/switch-org`; router: `GET|POST /governance/consent`, `POST /governance/consent/{id}/revoke`, `GET /governance/consent/{id}/data`, `GET /governance/consent/received`, `GET|POST /governance/members`, `PATCH /governance/members/{id}`, `GET /governance/audit`, `POST /governance/requests/export|deletion`, `GET /governance/requests`; models: `Organization`, `AppUser`, `Membership`, `AuthSession`, `ConsentGrant` (composite idempotency index aligned with p01_0003), `AuditEvent`, `DataRequest`; audit: `record_event` (idempotent, org-scoped ids) | organizations, app_users, memberships, auth_sessions, consent_grants, audit_events, data_requests tables | tests/integration/test_auth_sessions.py, test_tenant_isolation.py, test_consent_lifecycle.py, test_consent_idempotency.py, test_team_audit_requests.py | db, security, clock, permissions, auth_deps, farm models (consent scope) |
| `api/app/modules/farm` | Season/Field records + org-scoped, authenticated farm endpoints (list/detail/export; ownership constraint in the query) | router: `GET /api/v1/farm/fields`, `GET /api/v1/farm/fields/{id}`, `GET /api/v1/farm/export.csv`; models: `Season`, `Field` | seasons, fields tables | tests/integration/test_farm_fields.py, test_tenant_isolation.py | db, errors, auth_deps, governance audit, provenance, governance models |
| `migrations/` | Alembic forward migrations (`p00_0001` foundation, `p01_0002` governance schema, `p01_0003` review-01: org-scoped consent idempotency index) | `alembic upgrade head` (env.py imports app metadata) | schema DDL | every integration test runs migrations; upgrade path test_persistence_and_reset.py | api.app.config, api.app.db |
| `web/` | Responsive React/Vite/TS shell: sign-in, session banner, user menu (org switch), org-keyed remount of scoped routes, 401-event clearing of protected data, role-aware governance page (consent/team/audit/requests), provider shared-data panel, portals + robotics, API status | `web/src/App.tsx`, `web/src/auth/AuthContext.tsx`, pages in `web/src/pages/`, shared components in `web/src/components/` | SPA only (no business logic) | tests/ui/test_shell_smoke.py | api (types mirror responses) |
| `scripts/` | setup.sh, dev.sh (run), seed.py, reset_demo.py, verify_phase.py (phase gate command), acceptance_p00.sh, acceptance_p01.sh, screenshots_p00.py, screenshots_p01.py | see each file header | — | verify_phase runs them; CLI behavior covered in tests/integration/test_persistence_and_reset.py | api package |
| `tests/` | Unit (security/permissions/clock, seed logic, ids), integration (auth, tenant isolation, consent + idempotency, team/audit, demo security, seed-vs-reset, persistence + upgrade), UI smoke (Playwright, desktop+mobile, org switching) | pytest from repo root | — | — | api, web/dist (UI only) |
| `docs/` | decisions/, reports/ (phase reports + evidence assets) | — | — | — | — |
| `master-plan/` | Preserved Master Plan v1.0 specification package (specs, phases, fixtures, templates) — reference, do not edit | `master-plan/README.md` | specification | MANIFEST.sha256 verified at P00 | — |

## Phase-to-module history

- **P00:** walking skeleton — system, demo, farm (read-only), governance models, migrations p00_0001, web shell, verification command.
- **P01 (this phase):** real session auth (scrypt + server-side sessions + CSRF), role/permission matrix, tenant scoping with cross-tenant deny, consent lifecycle with expiry/revocation/version conflicts/idempotency, team management, org-scoped audit, data requests, demo clock, governance + login + provider-shared UI, migration p01_0002.

## Conventions

- API under `/api/v1`; errors always in the envelope from `api/app/errors.py`.
- Seeded demo rows are always `origin=SYNTHETIC` with `source_ref` pointing at the fixture; demo passwords are `demo-<USER_REF>` (demo mode only).
- Authorization decisions are server-side only (`auth_deps.py` + `permissions.py`); the UI renders states, it never decides access.
- Time decisions (sessions, consent expiry) go through `clock.utcnow()` so the demo clock and tests are deterministic.
- Pinned deps: `api/requirements*.txt`, `web/package.json` + `package-lock.json`.
- Verification: `python scripts/verify_phase.py P01` (cumulative; later phases append steps).
