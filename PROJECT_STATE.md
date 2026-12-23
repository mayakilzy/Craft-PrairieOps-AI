# Live project state

**Package version:** 0.1.0 (implementation)
**Active phase:** P02 — Farm digital twin (READY_FOR_REVIEW after corrective iteration review-01, branch `p02-farm-digital-twin`)
**Status:** P00 + P01 APPROVED (merged `main` = `8eb7aa2` baseline with maintenance); P02 implemented + review-01 corrections, awaiting owner re-review
**Last approved phase:** P01 (approved by Ayman, owner, 2026-12-23 — merged at `7c3a7de`, see PROGRESS.json)
**P02 verification (review-02):** `python scripts/verify_phase.py P02` → exit 0, **8/8 steps, 289 tests passed** (66 unit, 194 integration, 29 UI, incl. forward-migration from p02_0004), acceptance P01 35/35 + **P02 72/72 PASS**. (Review-01 count corrected: 59/189/29 = 277.)
**Next:** owner review of P03 (docs/reports/P03_2026-12-23.md) → approval → merge into `main` → P04 (optimization / harvest planning)

## P03 — climate and crop signals, readiness and prediction (2026-12-23, READY_FOR_REVIEW)

Implemented on branch `p03-signals` from the approved P02 baseline (b5b4351):

- **Weather signals (A):** `api/app/modules/signals/` — normalized
  WeatherSignal rows (source, issued/valid/expires, forecast vs observed,
  value+unit, quality, provenance), adapter protocol with three explicit
  modes (SYNTHETIC deterministic fixture generator; PUBLIC documented
  connector with validated manual public ingest, live fetch disabled by
  default — ECCC MSC GeoMet is the documented candidate; UNAVAILABLE),
  last-valid-data cache with retrieval/error state, injected clock, no
  silent synthetic fallback under any badge. Settings:
  `PRAIRIEOPS_SIGNALS_MODE`, `PRAIRIEOPS_PUBLIC_ADAPTER_ENABLED`.
- **Readiness & windows (B):** slot evaluator returns
  ELIGIBLE/INELIGIBLE/UNKNOWN with reason codes and rule id+version; hard
  closures take precedence; stale/missing inputs or unknown readiness
  never grant eligibility; forecast candidates are uncertain estimates,
  user-confirmed windows are separate, hypothetical scenarios carry
  MANUAL_ASSUMPTION provenance and are never execution-ready; readiness
  changes mark prior assessments stale (preserved, versioned) and emit
  `farm.readiness.updated` domain events for the P04 planner.
- **Interface (C):** Weather/Crop tab in the farm portal (signals table
  with freshness badges and provenance, alerts, readiness form, window
  assessment with reasons, confirm/hypothetical forms, baseline
  evaluation panel) — desktop and mobile.
- **Evaluation (D):** transparent baseline pipeline — validated
  labels/issued timestamps (future-leakage records rejected),
  chronological train/holdout split, constant empirical-rate baseline,
  Brier score, counts and coverage, persisted versioned runs with data
  lineage (fixture sha256) and limitations; INSUFFICIENT_DATA when
  samples are too few. The signals_case.json fixture reproduces train
  rate 0.5, holdout Brier 0.25, 4 train / 2 holdout — computed from the
  records, never hardcoded.

Verification: `python scripts/verify_phase.py P03` → exit 0, **9/9 steps,
345 tests (93 unit, 220 integration, 32 UI)**; acceptance P01 35/35 +
P02 72/72 + **P03 37/37 PASS**. Not merged; no P04 work started.

## P02 review-02 corrections (2026-12-23)

1. **Geospatial correctness gaps**: edge-midpoint (segment-interior) sampling
   in overlap detection and hole/part conflict tests catches the
   horizontally-offset-rectangle family; interior probes (centroid +
   centroid-to-vertex spokes) must be strictly interior to their OWN
   geometry, so a polygon inside another field's hole — even filling it
   exactly — is not an overlap; hole validation covers the whole hole
   boundary (centroid-only was insufficient); geometries smaller than the
   0.01 ac persistence precision are rejected with structured errors and
   compare_area never raises. Pure-Python engine retained — the four gaps
   needed ~40 lines, not a GEOS dependency.
2. **Complete safe demo reset**: the reset now deletes demo-flagged seasons
   (not only SYNTHETIC ones) in FK order after their fields; imports are
   demo-disposable ONLY with the explicit `disposable_demo` acknowledgment
   (a checkbox in the import wizard) — unacknowledged imports block a demo
   reset fail-closed; e2e API and CLI tests verify fixture restoration with
   no orphans.
3. **ORM metadata alignment**: the six twin models declare the composite
   unique (org, ref) indexes matching p02_0005 exactly (no globally-unique
   ref columns remain in the ORM); a metadata-vs-migrated-schema
   regression test locks the consistency. No new migration — the database
   schema was already correct.

## P02 review-01 corrections (2026-12-23)

All six review tasks fixed on the same branch, no history rewrite:
1. **Geometry updates**: computed acreage persists with every boundary change,
   comparisons recompute from final values, DECLARED_ONLY→geometry transitions
   work, reactivation applies the same-season overlap gate, non-finite acreage
   rejected (allow_inf_nan=False) everywhere.
2. **Geospatial validation**: holes must lie inside their exterior and not
   overlap each other; MultiPolygon parts must not overlap (no acreage
   inflation); boundary-only contact between fields is distinct from area
   overlap (ray-casting is boundary-aware; proper crossings require strict
   sign changes); extent guard rejects spans >5°; degenerate input yields
   structured errors. Kept the pure-Python engine (no new dependency) —
   trade-off documented in the report.
3. **Import/export**: same-batch overlaps detected in preview and commit;
   geometry-free CSV fields represented honestly (geometry: null, "None"
   badge) across list/detail/summary/map/GeoJSON export; malformed JSON/CRS/
   timestamps degrade to row errors, never 500s; archived-field task imports
   rejected (parity with the API); CSV formula-injection guard on text
   cells; export provenance distinguishes fixture vs user-entered/imported.
4. **Org-scoped references** (migration `p02_0005`): composite unique
   indexes per (org, ref) for fields/machines/operators/storage/tasks/seasons,
   IntegrityError races translated to 409s, the shared synthetic season is
   the explicit exception, seeding lookups are org-scoped, forward migration
   from p02_0004 verified with data preservation.
5. **Lifecycle integrity**: task updates are atomic compare-and-swap on
   state_version (concurrent same-version writers cannot both win — tested
   with real threads); forward-only status transitions (DONE never becomes
   PENDING); summary is season-scoped with an honest overlap note; the demo
   flag on twin rows resolves the DERIVED-vs-reset conflict (demo-mode
   workflows stay resettable, genuine non-demo data still blocks the reset,
   nothing relabeled); re-seeding is create-only (edits to machines,
   availability intervals and tasks survive); demo import markers clear on
   reset so the import demo replays.
6. **Minimal UI**: task creation form, machine/operator/storage edit and
   deactivate controls, availability removal, field archive/reactivate,
   season creation, "no boundary" and "unavailable" honest labels, season
   breakdown in the summary card, per-season timezone-formatted times;
   read-only roles verified to see no mutation controls.

## P02 implementation summary (2026-12-23)

- **Geospatial engine** (`api/app/modules/farm/geo.py`): pure-Python GeoJSON
  Polygon/MultiPolygon validation (type, finite/range coordinates, closed
  rings, self-intersection, positive area, supported CRS), spherical
  geodesic acreage (never degrees squared), bbox/centroid, overlap
  detection — no external spatial library, fully offline and deterministic.
- **Data model** (migration `p02_0004`): farm profiles (region/IANA
  timezone/units), org-scoped seasons with crop windows, fields with
  computed acreage kept SEPARATE from declared (WITHIN_TOLERANCE /
  REVIEW_REQUIRED at the documented 5% demo tolerance), crop readiness
  records, machines, operator resources, explicit availability intervals,
  storage/transport (tonnes), work tasks (no negative area / no
  over-completion), and transactional domain events (CONTRACTS §5 envelope)
  for the later planner. Existing fields backfilled by the migration using
  the same geo engine.
- **Import/export** (`farm/exchange.py`): GeoJSON field import and CSV
  import for fields/machines/operators/tasks with documented schemas and
  units; preview parses and validates WITHOUT writes; commit is atomic or
  per-row with explicit confirmation; duplicate identifiers (in-file and
  against existing records) and repeat sources (content hash) are
  recognized and refused — no silent repair, unbounded input rejected.
  Authorized exports: fields CSV (P01 shape extended), fields GeoJSON with
  provenance/units, resources CSV per type.
- **API surface**: 20 farm routes (seasons, fields CRUD + archive guard,
  readiness, summary with acreage/assets/freshness/overlap pairs,
  machines/operators/availability/storage/tasks) — all org-scoped, writes
  behind `farm.manage` + CSRF, version guards on updates, same-season
  overlap requires explicit `accept_overlap` acknowledgement (ENGINES §1).
- **Frontend**: FarmPortal rebuilt as a tabbed portal — local vector SVG
  field map (no basemap dependency, overlap highlighting), summary cards,
  fields table with area-review badges, resource center with compact forms,
  work task completion, and the import wizard (preview → review → commit).
  Responsive: verified at 375px with no horizontal overflow.
- **Seeding**: planner_case.json resources/tasks become scoped records
  (machine C1, operator O1, availability intervals and task windows derived
  from fixture slots); farm profiles for field-owning orgs; reset extended
  to the new tables with the same fail-closed guards.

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
243 passing tests (28 unit, 190 integration, 25 UI). Master plan preserved unchanged.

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

- `python scripts/verify_phase.py P02` → exit 0, 8/8 steps (backend lint/format,
  web typecheck/lint/build, tests, acceptance-p01, acceptance-p02),
  **277 tests passed** (30 unit, 189 integration, 29 UI).
- `bash scripts/acceptance_p02.sh` → **66/66 PASS** against a live server
  (T01–T06 + the 16 review-01 evidence checks), output at
  docs/reports/assets_p02/acceptance_output_review01.txt.
- `bash scripts/acceptance_p01.sh` → 35/35 PASS (cumulative regression).
- Upgrade path verified on a real p01_0002 database (legacy rows + grant) →
  p01_0003 → p02_0004 including the computed-acreage backfill.
- Evidence: docs/reports/P02_2026-12-23.md, screenshots (desktop + mobile) in
  docs/reports/assets_p02/, all prior P00/P01 evidence preserved.

## Known blockers / honest limits

- No rate limiting on login in the demo (documented; production path would add it).
- The demo clock expires its operator's own session when jumped forward; the operator
  re-signs-in to clear it (demo tooling only, documented and tested).
- Audit events do not include a retention policy yet (P09+ scope).
- request_summary/field_summary field split and the PENDING-scope withholding in the
  received listing are documented interpretations — adjustable on reviewer feedback.
- No field data, live OEM access, production agronomy calibration or partners assumed.
- P02: the map is a local vector rendering (no basemap tiles by design — offline
  first); readiness windows/rule engine, forecasts and planning are P03/P04 scope;
  the demo fixture leaves storage/transport intentionally unconstrained; domain
  events are recorded but not yet consumed (planner arrives in P04).

## Navigation

See ROADMAP.md in master-plan/, MODULE_MAP.md, PROGRESS.json, and phase reports under
docs/reports/. After each phase, replace this handoff with a compact factual summary.
