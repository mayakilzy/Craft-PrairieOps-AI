# Live project state

**Package version:** 0.1.0 (implementation)
**Active phase:** P04 — harvest constraint planner (in preparation on `p04-harvest-optimizer` from the approved main baseline)
**Status:** P00 + P01 + P02 + P03 APPROVED and MERGED (`main` = `0979753`, P03 merge commit; tested P03 implementation `ae8845d`, pre-merge maintenance `7c262c8`)
**Last approved phase:** P03 (approved by Ayman 2026-12-24 on ChatGPT's conditional review; approval record docs/reports/P03_APPROVAL_2026-12-24.md)
**P03 approval verification:** `python scripts/verify_phase.py P03` on the maintenance commit `7c262c8` AND on merged `main` (`0979753`) → exit 0, **9/9 steps, 431 tests passed** (129 unit, 266 integration, 32 UI), acceptance P01 35/35 + P02 72/72 + P03 37/37 PASS
**Next:** implement P04 (Harvest Constraint Planner) on `p04-harvest-optimizer` per master-plan/phases/P04_HARVEST_OPTIMIZER.md — snapshots, greedy baseline, improvement engine, independent verifier, replanning, farm portal

## P03 approval record (2026-12-24)

P03 (climate and crop signals, readiness and prediction) is APPROVED and
MERGED into `main` (merge commit `0979753`, branch history preserved —
no fast-forward, no force-push):

- Tested review-02 implementation: `ae8845d` (423 tests, 9/9 verify steps
  — ChatGPT's independent review accepted all four corrective tasks).
- Conditional approval: two pre-merge maintenance cases, both fixed at
  `7c262c8` (431 tests, 9/9 verify steps):
  1. **Authoritative rule version** — databases from earlier P03
     revisions may hold several active versions of one rule id; only the
     highest active version can now grant operational eligibility or
     confirmation (evaluation with an explicit older-but-active version →
     422 rule_not_active; confirmation under it → 422 naming the
     authoritative version; historical rows and org isolation preserved;
     creating a new version re-establishes the single-active invariant).
  2. **Unresolved signal provenance** — eligibility distinguishes a
     genuinely signal-independent readiness-only window (signal_id NULL,
     mode-independent) from a signal-dependent row whose origin could not
     be resolved (fails CLOSED with reason signal_origin_unresolved); the
     confirmed row records the actual revalidated signal basis so the
     confirmation response and later listings agree by construction.
- Merged-baseline cumulative verification: 9/9 steps, 431 tests, all
  acceptance scenarios P01–P03 green (logs:
  docs/reports/assets_p03/verify_output_maintenance.txt,
  verify_output_merged.txt).
- Approval evidence published to repo-info under
  `Craft-PrairieOps-AI/P03/approval/`.

## P05 — scenario simulator, economics and decision memory (2026-12-24, READY_FOR_REVIEW)

Immutable what-if scenario branches (fork a plan snapshot with typed
changes, run the deterministic P04 planner, MODELED labels, explicit
discard); a pure Decimal/cents CAD comparator (expected loss, modeled
advantage — never an observed saving — break-even with NOT_APPLICABLE /
out-of-range honesty, weighted mutually exclusive scenario sets
validated to sum to 1, sensitivity grids, assumptions and omitted
categories); authorized, version-specific plan approval (exact candidate
version, independent verification, current data, unknown constraints
block, explicit partial acknowledgment, superseded/withdrawn states);
decision records and an actual-observation/outcome ledger with evidence
provenance, aggregate limits (no double counting), replacement-style
corrections and modeled-vs-observed shown side by side (never causal
savings); scoped domain events (scenario.branch.*, plan.approved,
plan.decision.withdrawn, outcome.recorded); an "Economics & decisions"
farm-portal tab. Acceptance T01–T06: 40/40 checks (fixture-exact
6400/5100/1300, 1600/3900/−2300, 0/3500, break-even 0.2916666667).
Report: docs/reports/P05_2026-12-24.md.

## P04 review-01 corrections (2026-12-24, commit 15f565e)

Focused corrective round on the accepted architecture: canonical
disruption structure; forward-only horizon alignment (midnight-based,
non-hourly consistent); field-identity field-slot conflicts (engine +
independent verifier, with counterexample regression); strict assignment
quantities (NaN/inf/bool/nonpositive), canonical-timestamp consistency
and floored capacity/tonnage budgets; baseline verified before becoming
the incumbent (verified safe fallback); rule-aware P03 window
authorization (operation, crop scope, current-active rule version,
archived-field skip); CASE feasibility never presented as operational
readiness; honest storage (nominal-capacity assumption) and transport
(never silent per-slot throughput); compact fingerprint freshness
(availability, storage, fields, windows, elapsed slots, mode) and live
FARM_DATA replan reconciliation (performed acreage never subtracted
twice, elapsed slots excluded, hypothetical changes as explicit scenario
assumptions); bounded-search fixes (cooperative deadline everywhere, lazy
move generation, REASSIGN release-first, smallest-signature tie-break,
named blocking constraints, structured validation for malformed
records). 530 tests, acceptance 52/52, verify 10/10. Report:
docs/reports/P04_REVIEW-01_2026-12-24.md.

## P04 — harvest constraint planner (2026-12-24, READY_FOR_REVIEW)

Implemented on branch `p04-harvest-optimizer` from the approved P03
baseline (7fe0cb7): immutable PlanSnapshots (explicit case records +
live farm-data capture honoring the P03 effective-eligibility contract,
fail-closed unknown constraints, elapsed time never scheduled);
deterministic greedy baseline; bounded first-improvement local search
(lexicographic weighted acreage → supplied soft cost → stable
tie-break; optimality never claimed; demonstrated improvement over
greedy); INDEPENDENT hard-constraint verifier (corrupted output
rejected, unknowns block execution readiness); replan forking with
typed changes (performed work never rescheduled) + diffs + data-driven
outdated detection; /plans API + Harvest plan portal tab; acceptance
T01–T07 green (51 checks). Report: docs/reports/P04_2026-12-24.md.

## P03 review-02 final corrections (2026-12-24)

All four review tasks fixed on the same branch, no history rewrite, no
schema change (legacy safety via an effective guard):
1. **Rule version lifecycle:** versions are created sequentially (next =
   latest+1, out-of-order → 409); a new version supersedes and DEACTIVATES
   earlier ones (rows kept for traceability); explicit evaluation with a
   superseded version → 422 rule_not_active naming the active version;
   confirmation still requires the original rule active; org isolation
   regression included.
2. **Atomic confirmation + legacy safety:** the source-assessment
   supersession is a compare-and-set UPDATE (id+org+expected version+
   not-stale) — one concurrent winner, claim + confirmed row + event in
   one transaction, loser gets an explicit 409 conflict or stale 422; real
   threaded concurrency regression (stress-verified). Legacy pre-p03_0007
   confirmed rows (flag set, no confirmation metadata) never surface as
   execution-ready — complete provenance is required.
3. **Mode-aware operational evidence:** new shared
   signals/eligibility.py effective check (P04 contract): stored flag +
   complete provenance + not stale + not expired + signal-origin/mode
   compatibility (synthetic ≠ public operational; UNAVAILABLE grants
   nothing; readiness-only windows are mode-independent). Decision
   signals are mode-scoped; each slot / confirmed bounds resolves its own
   fully-covering sample (deterministic quality→newest selector; ambient
   latest keeps honest STALE classification); cached data stays visible
   with honest provenance; mode-switch regressions (SYNTHETIC→PUBLIC /
   UNAVAILABLE) and a valid public-origin path included.
4. **Evaluation leakage:** chronological_split enforces
   max(train event) < min(holdout issued_at) — training labels must exist
   before the earliest holdout forecast issuance (the review's
   counterexample now rejected); structured INSUFFICIENT_DATA for invalid
   explicit and unavoidable default partitions; split records the cutoff;
   the fixture still computes 0.5 / 0.25 / 4 / 2.

## P03 review-01 corrections (2026-12-24)

All six review tasks fixed on the same branch, no history rewrite:
1. **Eligibility/temporal coverage:** stale/missing REQUIRED signals and unknown
   readiness never grant eligibility (freshness flag cannot bypass); full-slot
   signal coverage (overlap insufficient); future-issued signals never fresh;
   expiry boundary unified (>=); final slot clipped to the window end;
   documented slot limit (480) with structured 422s; rule crop/operation
   scope enforced at evaluation, confirmation and hypothetical.
2. **Authoritative confirmation:** confirm targets one stored assessment id +
   expected state version, revalidates current inputs with the original rule,
   rejects stale/expired/unknown/ineligible/hypothetical/hard-closed
   assessments, records confirming user/time/source (migration p03_0007),
   marks the source candidate superseded; effective execution-ready gates on
   stale + time-expiry at read (API and UI).
3. **Unified readiness lifecycle:** signals/readiness.py shared by the P02
   farm endpoint and the P03 signals endpoint (invalidation + consistent
   farm.readiness.updated events with the readiness record id and observation
   sequence); refresh, public ingest and new rule versions invalidate
   affected assessments; event origin/demo labels honest (public ingest is
   PUBLIC/non-demo).
4. **Public ingest normalization:** probability units normalized (fraction
   stored, percent converted), temporal relationships validated (expires ≥
   valid_to), quality vocabulary; decision paths consume only OK/GOOD/
   CORRECTED signals; configured mode authoritative in /status and /current;
   ingested rows are real PUBLIC data (demo flag off — reset fails closed).
5. **Evaluation gaps:** partitions disjoint + strictly chronological with
   count validation; equal-time records never straddle the train/holdout
   boundary; invalid partitions are structured INSUFFICIENT_DATA results,
   never 500s; model identity and inline-records sha256 lineage; the fixture
   still computes 0.5 / 0.25 / 4 / 2.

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

- `python scripts/verify_phase.py P03` → exit 0, **9/9 steps** (backend
  lint/format, web typecheck/lint/build, tests, acceptance-p01/p02/p03),
  **431 tests passed** (129 unit, 266 integration, 32 UI) at the merged
  main baseline `0979753` (maintenance commit `7c262c8` verified
  identically) — logs docs/reports/assets_p03/
  verify_output_maintenance.txt and verify_output_merged.txt.
- `bash scripts/acceptance_p03.sh` → **P03 ACCEPTANCE: ALL CHECKS PASSED**
  (T01–T06), output at docs/reports/assets_p03/acceptance_output_review02.txt.
- `bash scripts/acceptance_p01.sh` → 35/35 PASS; `bash
  scripts/acceptance_p02.sh` → 72/72 PASS (cumulative regression, re-run
  inside verify_phase).
- Upgrade path exercised by every integration test through `p03_0007`
  (no new migration in review-02 or the pre-merge maintenance; legacy
  rows are handled by effective eligibility guards).
- Evidence: docs/reports/P03_2026-12-23.md + P03_REVIEW-01 +
  P03_REVIEW-02 + P03_APPROVAL records, logs and screenshots in
  docs/reports/assets_p03/, all prior evidence preserved.

## Known blockers / honest limits

- No rate limiting on login in the demo (documented; production path would add it).
- The demo clock expires its operator's own session when jumped forward; the operator
  re-signs-in to clear it (demo tooling only, documented and tested).
- Audit events do not include a retention policy yet (P09+ scope).
- request_summary/field_summary field split and the PENDING-scope withholding in the
  received listing are documented interpretations — adjustable on reviewer feedback.
- No field data, live OEM access, production agronomy calibration or partners assumed.
- P03: no live public connector (ECCC MSC GeoMet documented as candidate; manual
  ingest is the authorized offline path); refresh invalidation is org-wide (coarse,
  documented); the evaluation demonstrates pipeline mechanics on synthetic labels,
  not agronomic validity; the remaining Dependabot alert (#1, moderate) is a
  maintenance follow-up — local pip-audit/npm audit clean.
- Domain events are recorded but not yet consumed (planner arrives in P04).

## Navigation

See ROADMAP.md in master-plan/, MODULE_MAP.md, PROGRESS.json, and phase reports under
docs/reports/. After each phase, replace this handoff with a compact factual summary.
