# Craft PrairieOps AI — Implementation

Agricultural intelligence platform for Saskatchewan farm, industrial and
regional users (three portals, one shared core). This repository contains
the **implementation**; the product specification lives unchanged in
[`master-plan/`](master-plan/README.md) — start there for scope, phases and
contracts.

**Status:** P00 — Foundation and walking skeleton (in review).
All data in this environment is SYNTHETIC demo data.

## Stack (pinned at P00)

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
#   → http://127.0.0.1:8000  (web shell)
#   → http://127.0.0.1:8000/docs  (OpenAPI)
#   → http://127.0.0.1:8000/api/v1/health | /api/v1/ready

# Optional: web development server with hot reload (proxies /api to :8000)
cd web && npm run dev   # → http://localhost:5173
```

## Command reference

| Task | Command |
|---|---|
| Full local setup (deps + migrate + seed) | `bash scripts/setup.sh` |
| Apply DB migrations | `alembic upgrade head` |
| Seed demo data (idempotent, re-run safe) | `python scripts/seed.py` |
| Start app (API + built web) | `bash scripts/dev.sh` |
| **Phase verification (CI, all checks)** | `python scripts/verify_phase.py P00` |
| Reset demo data (guarded: demo DB only) | `python scripts/reset_demo.py` |
| Backend lint / format | `ruff check api tests scripts migrations` · `ruff format …` |
| Web typecheck / lint / build | `cd web && npm run typecheck` · `npm run lint` · `npm run build` |
| All tests | `python -m pytest tests` |
| UI smoke only (needs `web/dist`) | `python -m pytest tests/ui` |
| P00 acceptance evidence run | `bash scripts/acceptance_p00.sh` |

## Configuration

Copy [`env.example`](env.example) to `.env` or export the variables — all
prefixed `PRAIRIEOPS_`, no credentials required. Key settings:
`PRAIRIEOPS_DATABASE_URL` (default `sqlite:///./data/prairieops.db`) and
`PRAIRIEOPS_DEMO_MODE` (default `true`; the demo reset and persona data are
refused/reflected only in demo mode).

## Repository layout

```
api/          FastAPI app (modules: system, demo, governance, farm)
migrations/   Alembic migrations (seed is separate, in scripts/)
web/          React/Vite/TS responsive shell (three portals + robotics)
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
