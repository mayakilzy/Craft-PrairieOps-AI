# Dependency and maintenance check — P01 baseline (post-approval)

**Date:** 2026-12-23
**Scope:** owner-requested maintenance between the P01 approval and P02 start —
diagnose the three GitHub Dependabot alerts (moderate) reported on the default
branch, apply compatible security updates, and land two small maintenance items.
**Baseline:** `main` at `a49e2cd` (P01 merged at `7c3a7de`).

## Diagnosis

npm audit on `web/` (pinned `package-lock.json`): **0 vulnerabilities** — the
alerts all came from the Python (pip) ecosystem. `pip-audit` against
`api/requirements.txt` (resolved tree) found one direct and five transitive
advisories:

| Package | Installed | Advisory | Severity | Fixed in | Direct? |
|---|---|---|---|---|---|
| pydantic-settings | 2.13.1 | CVE-2026-58203 / GHSA-4xgf-cpjx-pc3j — `NestedSecretsSettingsSource` symlink escape in `secrets_dir` when `secrets_nested_subdir=True` | moderate | 2.14.2 | yes |
| starlette (via fastapi) | 0.50.0 | CVE-2026-48710 / GHSA-86qp-5c8j-p5mr — Host header used to reconstruct URLs without validation | moderate | 1.0.1 | transitive |
| starlette (via fastapi) | 0.50.0 | CVE-2026-48817 / GHSA-x746-7m8f-x49c — `HTTPEndpoint` handler lookup via unrestricted `getattr` | moderate | 1.1.0 | transitive |
| starlette (via fastapi) | 0.50.0 | CVE-2026-48818 / GHSA-wqp7-x3pw-xc5r — `StaticFiles` UNC-path resolution on Windows | moderate | 1.1.0 | transitive |
| starlette (via fastapi) | 0.50.0 | CVE-2026-54282 / GHSA-jp82-jpqv-5vv3 — request path not validated before `request.url` reconstruction | moderate | 1.3.0 | transitive |
| starlette (via fastapi) | 0.50.0 | CVE-2026-54283 / GHSA-82w8-qh3p-5jfq — `request.form()` field/size limits ignored for urlencoded bodies | moderate | 1.3.1 | transitive |

GitHub reported these as three moderate alerts (Dependabot deduplicates per
package); the local audit above lists each advisory individually.

## Applicability assessment (before the update)

- **pydantic-settings**: our `Settings` class reads environment variables and an
  explicit database URL only — no `secrets_dir`, no `secrets_nested_subdir`.
  Not directly exploitable, but the fix version is in the same 2.x line.
- **starlette — Host header / `request.url` reconstruction**: we serve a JSON API
  plus a same-origin SPA; no password-reset or absolute-link generation derived
  from `request.url`. Low applicability.
- **starlette — `HTTPEndpoint` getattr**: we use `APIRouter` function endpoints
  exclusively, no `HTTPEndpoint` classes. Not reachable.
- **starlette — StaticFiles UNC path**: Windows-only path class; deployments run
  on Linux. Not applicable to our environment, harmless to fix.
- **starlette — `form()` urlencoded limits**: all our bodies are JSON parsed by
  pydantic; `request.form()` is never called. Not reachable.

## Applied updates (compatible, minimal, no major-version jumps)

- `fastapi==0.128.0` → **`fastapi==0.168.4`** (same 0.x line; 0.165.0 is the
  first release built against starlette 1.x with floor `starlette>=1.6.0`).
  Choosing the latest 0.x patch release rather than the 0.165.0 first cut
  keeps the starlette-1.x integration on its most-tested patch level.
- `pydantic-settings==2.13.1` → **`2.14.2`** — the exact security-fix release,
  no further churn to 2.16.x.
- starlette resolves transitively to **1.11.2** (floor `>=1.6.0` covers all six
  advisory fixes: 1.0.1 / 1.1.0 / 1.3.0 / 1.3.1). We do not pin starlette
  directly, preserving the existing convention of pinning direct deps only.
- uvicorn 0.44.0, pydantic 2.12.5, SQLAlchemy 2.1.10, alembic 1.20.1: **no
  advisories, unchanged**.

Result: `pip-audit -r api/requirements.txt` → **"No known vulnerabilities
found"**; `npm audit` in `web/` → **0 vulnerabilities**. No alerts dismissed,
suppressed or deferred — all resolved by upgrades. No lockfile downgrades, no
`pip-audit` ignore files.

## Maintenance items landed in the same commit

1. `test_concurrent_retries_preserve_consistency` now asserts **both workers
   completed and recorded a response** (`set(results) == {"owner", "manager"}`)
   before comparing statuses — a silently-crashed thread can no longer look
   like success.
2. The synthetic persona filtering in `demo/router.py` now also requires
   **`Membership.origin == SYNTHETIC`** (previously only the user and the
   organization were filtered): a non-synthetic membership row between two
   synthetic records stays hidden. Regression test added
   (`test_personas_hide_non_synthetic_membership_rows`).

## Verification (cumulative, on the updated baseline)

- `python scripts/verify_phase.py P01` → exit 0, 7/7 steps, **160 tests
  passed** (25 unit, 115 integration, 20 UI), acceptance 35/35 PASS
  (log: `P01_verify_output_maintenance.txt`).
- The full suite passing on fastapi 0.168.4 / starlette 1.11.2 doubles as the
  compatibility check for the framework jump: auth, CSRF, sessions, consent,
  idempotency, tenant isolation, audit and acceptance flows are all green.

## Environment observation (no action required in-repo)

The sandbox's shared Python environment also hosts an unrelated preinstalled
tool (`gradio 6.3.0`) that declares `starlette<1.0`; pip prints a resolver
notice about it. Our application does not import gradio, its code lives outside
this repository, and all application tests pass — recorded here only for
completeness.

## Deferrals

None — every advisory was resolved by a compatible upgrade within the same
major-version line; nothing was suppressed.
