# Craft PrairieOps AI — Implementation

Agricultural intelligence platform for Saskatchewan farm, industrial and
regional users (three portals, one shared core). This repository contains
the **implementation**; the product specification lives unchanged in
[`master-plan/`](master-plan/README.md) — start there for scope, phases and
contracts.

**Status:** P04 — Harvest constraint planner (in development on
`p04-harvest-optimizer`); P00–P03 approved and merged into `main`
(P03 tested `ae8845d`, maintenance `7c262c8`, merge `0979753`).
All data in this environment is SYNTHETIC demo data.

## Stack (pinned at P01)

| Layer | Choice | Version |
|---|---|---|
| Backend | Python + FastAPI + SQLAlchemy | 3.12 / 0.128.0 / 2.1.10 |
| Migrations | Alembic | 1.20.1 |
| Database (dev/demo) | SQLite file (see [decision note](docs/decisions/2026-12-22_sqlite-dev-datastore.md); PostgreSQL/PostGIS remains the deployment target via the same SQLAlchemy/Alembic code) | — |
| Web | React + Vite + TypeScript | 19.3.1 / 8.4.5 / 5.9.3 |
| Tests | pytest + Playwright (Chromium, offline) | 9.0.2 / 1.57.0 |
| Lint/format | ruff (Python), ESLint + tsc (web) | 0.14.5 / 10.17.0 |

## Quick start

```bash
# 1) Install pinned dependencies (backend + web), migrate, seed
bash scripts/setup.sh

# 2) Start the application (API + built web shell on :8000)
bash scripts/dev.sh
#   → http://127.0.0.1:8000  (web shell; sign in from the header)
#   → http://127.0.0.1:8000/docs  (OpenAPI)
#   → http://127.0.0.1:8000/api/v1/health | /api/v1/ready

# Optional: web development server with hot reload (proxies /api to :8000)
cd web && npm run dev   # → http://localhost:5173
```

## Demo sign-in (P01)

All personas are SYNTHETIC demo users seeded from the fixture; there is no
real identity provider in the demo scope. The demo password for every
persona is **`demo-<USER_REF>`** (for example `demo-U_FARM_A_OWNER`).

| Persona | Organization | Role |
|---|---|---|
| `U_FARM_A_OWNER` | Prairie Demo Farm A | Farm Owner |
| `U_FARM_A_MANAGER` / `U_FARM_A_OPERATOR` / `U_FARM_A_ADVISOR` | Prairie Demo Farm A | Manager / Operator / Advisor |
| `U_FARM_B_OWNER` | Prairie Demo Farm B | Farm Owner |
| `U_IND_A_ADMIN` / `U_IND_A_DISPATCH` / `U_IND_A_ANALYST` | Demo Service & Equipment A | Industrial Admin / Dispatcher / Analyst |
| `U_IND_B_ADMIN` | Demo Manufacturing B | Industrial Admin |
| `U_REG_ADMIN` / `U_REG_ANALYST` | Regional portal | Regional Admin / Analyst |
| `U_PLATFORM` | System (demo) | Platform Admin |

Sessions are server-side rows (HttpOnly cookie) with expiry and logout;
mutations require the CSRF double-submit header. Setting
`PRAIRIEOPS_DEMO_MODE=false` disables persona sign-in and every demo
route (login answers `demo_disabled`).

## Command reference

| Task | Command |
|---|---|
| Full local setup (deps + migrate + seed) | `bash scripts/setup.sh` |
| Apply DB migrations | `alembic upgrade head` |
| Seed demo data (idempotent, re-run safe) | `python scripts/seed.py` |
| Start app (API + built web) | `bash scripts/dev.sh` |
| **Phase verification (CI, all checks)** | `python scripts/verify_phase.py P03` |
| Reset demo data (guarded: demo DB only) | `python scripts/reset_demo.py` |
| Backend lint / format | `ruff check api tests scripts migrations` · `ruff format …` |
| Web typecheck / lint / build | `cd web && npm run typecheck` · `npm run lint` · `npm run build` |
| All tests | `python -m pytest tests` |
| UI smoke only (needs `web/dist`) | `python -m pytest tests/ui` |
| P00–P03 acceptance evidence runs | `bash scripts/acceptance_p00.sh` · …`p01` · …`p02` · …`p03.sh` |
| P03 UI screenshots | `python scripts/screenshots_p03.py` |

## Configuration

Copy [`env.example`](env.example) to `.env` or export the variables — all
prefixed `PRAIRIEOPS_`, no credentials required. Key settings:
`PRAIRIEOPS_DATABASE_URL` (default `sqlite:///./data/prairieops.db`),
`PRAIRIEOPS_DEMO_MODE` (default `true`; the demo reset, persona data and
demo clock are refused outside demo mode) and
`PRAIRIEOPS_SESSION_TTL_MINUTES` (default `480`).

## Governance in P01 (what is enforced server-side)

- **Tenant scope** — farm data queries are filtered by the session's
  active organization; cross-tenant list/direct-ID/export access is denied
  (403 / generic 404 with no tenant leak), including for platform admins
  (no implicit universal read).
- **Consent lifecycle** — default deny; `SERVICE` grants name an explicit
  recipient and minimum field scope; `REGIONAL_AGG` / `TRAINING` are
  separate purposes. Expiry (via the demo clock) and revocation deny at
  access time; stale versions conflict (409); `Idempotency-Key` retries
  never duplicate.
- **Team** — org-type role policies, no self-promotion, membership
  disablement blocks sign-in.
- **Audit** — every mutation and denial leaves a minimal, redacted event
  scoped to the acting organization.

## Repository layout

```
api/          FastAPI app (modules: system, auth, governance, demo, farm)
migrations/   Alembic migrations (seed is separate, in scripts/)
web/          React/Vite/TS responsive shell (portals, sign-in, governance)
tests/        unit / integration / ui (Playwright)
scripts/      setup, dev, seed, reset_demo, verify_phase, acceptance, screenshots
docs/         decisions/ and reports/ (phase reports + evidence)
master-plan/  preserved Master Plan v1.0 specification package (reference)
```

Navigation for developers: [MODULE_MAP.md](MODULE_MAP.md) · live state:
[PROJECT_STATE.md](PROJECT_STATE.md) · [PROGRESS.json](PROGRESS.json)

## Demo reset and data safety

`POST /api/v1/demo/reset` and `scripts/reset_demo.py` delete and reseed demo
rows **only** when `PRAIRIEOPS_DEMO_MODE=true` **and** the database carries
the demo seed marker; otherwise they refuse with an explicit error. No
secrets exist in the repository; secrets would come from the environment.
