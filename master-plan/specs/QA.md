# Verification, evidence and release criteria

## 1. What "complete" means

A feature is done when the relevant UI/action/API/persistence/engine behavior actually works, failure states are tested, earlier behavior remains verified, and report links real evidence. A rendered static panel, fake data disguised as live, mocked business logic or a hard-coded expected output is not complete. Fixtures are input; expected values are independent assertions. Tests may mock only external service endpoints/time where appropriate. No phase report approval by model. Tests can remain small, targeted and cumulative.

## 2. Test layers

- Unit: math, time slots, constraints and verifier, geometry validation, consent policy, scenario/sensitivity calculations, aggregation, retrieval, telemetry.
- Integration: API + database with migrations, scoped auth, imports, plans persistence, event idempotence, service lifecycle, consent revoke, aggregate API, offline sync conflict; test DB separate. Do not mutate prod data.
- UI: essential interaction tests including loading/error/empty, keyboard accessible labels, responsive viewport, correct data badges. E2E from onboarding -> plan -> approval -> disruption -> request -> offer -> replan -> regional aggregation -> robotics observation. Use deterministic seed. Tests fail if nonfunctional button or invisible fake success is used.
- Security negative: guessing IDs across tenants, direct API misuse, role escalation, unauthorized share/revoke/training, expired quote, duplicate events, invalid input/upload, untrusted document injection, unauthorized device.
- Reproducibility: offline / no key defaults, deterministic clock and seed, clean build/migrate/seed from instructions. Actual logs and exit codes.
- Performance: P13 measure on documented environment, e.g. 100 fields / 20 machines / 72 h (or bounded equivalent) under realistic constraints; record solve time, status/limit, UI response and memory. Target candidate within 10s on local dev reference; if unmet, profile and document bounded timeout/fallback verified. Target not promise of all scales. Pagination and resource caps. No unbounded solver job.
- Audit: source lineage, actor/version, plan/query inputs, observed vs synthetic, no sensitive IDs exported across scopes.

P00 creates a stable command interface (recommended `python scripts/verify_phase.py P00`, or equivalent documented wrapper) with individual phase selection and cumulative fast tests; command must fail nonzero for failed tests, never suppress exits. Each phase extends relevant tests, records commands, counts, exit code. P13/P14 run full suite (unit+integration+UI) and smoke deploy, not only mocks. Maintain no-network default CI tests.

## 3. Reference fixture index

| File | Use | Acceptance phase |
|---|---|---|
| signals_case.json | freshness, readiness and held-out baseline metrics | P03, P13 |
| industrial_case.json | constrained scheduling, observed time and equipment comparisons | P08, P13 |
| planner_case.json | exact schedule coverage and outage/contractor scenarios | P04, P05, P07, P13 |
| economics_case.json | exact cost, break-even, sensitivity | P05, P13 |
| regional_case.json | distinct counts, sums, privacy suppression, dedupe | P10, P13 |
| seed_scenario.json | fictional orgs/personas/fields/resources and demonstration setup | P00–P03, P06–P13 |
| telemetry_case.json | ingest, duplicate, invalid, simulated obstacle | P12, P13 |
| copilot_case.json | scoped retrieval, cannot invent values, prompt injection | P11, P13 |

Use fixture data as mechanical test vectors, not agronomic scientific evidence. IDs are synthetic. Test expected results not UI screenshots alone. Extend test vectors without changing expected outcomes to make code pass; if spec error suspected, report and revise with reviewer if gate affected.

## 4. Phase report evidence

Report phase code, baseline/current commit (or explicitly no git), changes by file/module, feature IDs, tests as actual commands and outcomes, measurable results, demo instructions, unresolved failures/limitations, decisions, readiness recommendation. Include small screenshot or short recording references for UI where available, not a replacement for testing. Save to reports/Pxx_yyyy-mm-dd.md (create in implementation repo). State READY_FOR_REVIEW only if required gates passed; otherwise BLOCKED. Owner decides APPROVED; progress.json and state reflect actual authorization and commit. If approving a phase with waived item, explicitly record deviation and later dependency; do not hide.

## 5. Release criteria (P13–P14)

- Clean checkout/setup -> build, migrations, isolated demo seed, 3 portals with functioning navigation and actions. Restart preserves data. Demo reset is explicit and isolated.
- Deterministic examples reproduce expected planner/economics/regional values and failures.
- End-to-end workflow with consent sharing, revocation, exact offer version, replan not auto-approved, no region data leak.
- UI works accessible and responsive; test meaningful action; no placeholder controls masquerading as features.
- Proven tenant isolation and external adapters safe disabled/missing; AI output grounded and fallback.
- No secrets/live data, backup/restore actually tested with sample database, documented environment configuration and rollback/snapshot plan.
- Clear release notes: demo/synthetic or public, unvalidated models/field assumptions, external connection limits, not certified safety or official endorsement. No production machine control. Deploy instructions, logs/health, fault recovery, local and hosting requirements.

## 6. Pilot evidence gate — not a code development blocker

Before accessing private operational data or using recommendations in actual farm operations: written data use/roles/scope, consent and hosting/retention review; qualified crop/engineering partner; verified crop rules, costs, weather coverage and model validity; test on past data available at actual decision times and independent evaluation; shadow mode no real commands; monitored human approval; risk/incident/termination protocol and contracts/insurance as appropriate. Define baseline, coverage and metrics before pilot. Record actual time/acre/cost, model assumptions, observed vs counterfactual; no causal or province-wide savings claim without evidence. A project can still be released as an explicitly synthetic demo without satisfying real pilot prerequisites. Owner/research partner decide field rollout separately.

## 7. Completion audit matrix

Phase gates in phases/ are authoritative. Cross-phase essentials: FND all commands work; GOV deny and consent; GEO valid geometry; PRED explicit unknowns and baseline evaluation; OPT independent verifier, exact fixture; SIM immutable branches; ECO exact money; FARM usable offline and approval; IND scopes/versions; REG data provenance + suppression; AI sources and fallback; ROB safe simulation; DEMO integrated evidence; REL reproducible deploy and pilot limits. Add a compact feature-to-test mapping as phases proceed; avoid maintaining duplicated large checklists.
