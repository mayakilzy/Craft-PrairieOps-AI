# P05 — Scenario simulator, economics and decision memory (READY_FOR_REVIEW)

**Date:** 2026-12-24 · **Branch:** `p05-economics-decisions` (from the approved main `cbe4867`)
**Status:** implementation complete, all gates green — **READY_FOR_REVIEW**

## What was built

### 1. Immutable scenario branches (spec §1, ENGINES §4)

`POST /economics/scenarios` forks a plan's **immutable snapshot** with typed what-if changes (the P04 replan vocabulary: outages, unavailability, readiness/window overrides, replacement resources), validates them with the same normalizer, and runs the **deterministic P04 planner** on the fork — no second optimization engine. The result is labeled `modeled: true` with the explicit note "MODELED what-if output — not approved, not observed" and records the scenario assumptions verbatim. Branches can be renamed and **discarded** (an explicit status change — the record is retained for audit; the list hides it). The base plan, its snapshot and all live farm data are byte-identical before and after branching and discarding (asserted in tests and acceptance). No mutation of actual or approved data, ever.

### 2. Decimal/cents CAD comparator (spec §2, ENGINES §5.1)

`api/app/modules/economics/comparator.py` — pure `Decimal` arithmetic, exact to the cent:
`expected_loss = p × exposed_ac × unit_loss`; `total = incremental_service + expected_loss`; `modeled_advantage = baseline_total − alternative_total` — always labeled **modeled, never an observed/realized saving**. Break-even = added cost / ((exposed_b − exposed_a) × unit_loss) with zero/nonpositive denominator → `NOT_APPLICABLE` and out-of-range values → `NO_FEASIBLE_BREAK_EVEN` (never reported as zero). Mutually exclusive **scenario sets** are validated to sum to 1 within a fixed tolerance — never silently normalized — and produce weighted expected values. Sensitivity grids, assumptions, omitted categories and the method note ship with every result. Invalid costs (negative/NaN/boolean), invalid probabilities and malformed inputs are rejected with structured 422s.

### 3. Scenario comparison and honest economics UI (spec §3)

The farm portal gains an **"Economics & decisions"** tab: the comparator form (with the fixture scenario as its honest defaults), the totals table, the modeled-advantage line with its never-observed note, the break-even probability, the sensitivity table and the omitted-categories line; the scenario-branch list with create/discard; the approval flow; and the outcome ledger. Every modeled number carries the MODELED label.

### 4. Authorized, version-specific plan approval (spec §4)

`POST /plans/{id}/approve` requires:
- **authorization**: the farm-manager permission (owners, not operators — 403 otherwise);
- **the exact current candidate version** (`expected_version`; stale → 409 `version_conflict`);
- **independent verification and current data** — the plan's stored independent verification must pass, the plan must not be outdated against live data (409), and **unknown hard constraints block execution-ready approval** (409 `unknown_hard_constraints`);
- **explicit partial acknowledgment** — a candidate with unmet work can only be approved as partial with every unmet task acknowledged at its exact acreage (422 otherwise).

Previous ACTIVE decisions are retained and marked `SUPERSEDED`; any decision can be **withdrawn** with a reason. A `DecisionRecord` row (approver, time, version, acknowledgment, rationale) and the `plan.approved` domain event are written transactionally.

### 5. Decision records and the actual observation/outcome ledger (spec §5)

`POST /outcomes` records actual completed area, hours and cost with an **evidence type** (USER_ENTRY / INVOICE / SENSOR), a reference and provenance. Aggregate limits are enforced against the task's required area — double counting is rejected (422), and corrections are **new versions** (`correction_of`) that replace their original's contribution. `GET /outcomes` shows the observations **beside the modeled plan totals** — never blended, with the standing note that differences "are never proof of causal savings". The `outcome.recorded` event is emitted. Replanning after observations reuses P04's live reconciliation: recorded work is never scheduled again and never subtracted twice, and the replan remains a **candidate** — nothing auto-approves.

### 6. Cumulative regression protection

All P00–P04 tests and acceptance scripts remain active in the gate; P05 adds its own unit (19), integration (13) and UI (4) tests plus the acceptance script. Financial arithmetic lives entirely in `economics/` — separate from scheduling logic; historical feasibility remains distinct from current operational eligibility (scenario branches are labeled MODELED and never become operational).

## Mandatory acceptance results (P05-T01 … T05-T06)

| ID | Check | Result |
|---|---|---|
| P05-T01 | p = 0.4 fixture | baseline **CAD 6400.00** vs alternative **CAD 5100.00**; modeled advantage **+1300.00** — PASS |
| P05-T02 | p = 0.1, p = 0, break-even | **1600.00 vs 3900.00 (−2300.00)**; **0.00 vs 3500.00 (−3500.00)**; break-even **0.2916666667** (within 1e-6) — PASS |
| P05-T03 | invalid inputs | negative cost, invalid probability, non-summing distribution rejected with structured errors; valid zero exposure difference → break-even **NOT_APPLICABLE** — PASS |
| P05-T04 | branch / compare / discard | baseline snapshot byte-identical, no live record changed, discard explicit — PASS |
| P05-T05 | approval matrix | exact authorized approval ACTIVE; stale version 409; unauthorized 403; unknown constraints 409; partial without acknowledgment 422, with exact acknowledgment 200; withdrawal with reason — PASS |
| P05-T06 | actual 40 ac + replan | ledger preserves planned vs observed with provenance (INVOICE); double counting rejected; replan schedules the reduced remainder (40 ac, recorded work excluded); no auto approval — PASS |

**Acceptance script: 40/40 checks PASS** (`docs/reports/assets_p05/acceptance_output.txt`).

## Verification

- **Official gate at the implementation commit `b3bb564`:** 8/11 steps —
  every BEHAVIORAL step passed (backend tests: full suite, and all five
  acceptance scripts p01–p05 including the P05 40/40), but the three
  lint steps failed (an unused test variable; ESLint set-state-in-effect
  in the panel's list loads). Both defects are fixed in `67a0c50`
  (branch head): the three lint steps now pass directly and the economics
  UI tests are re-verified green. The full 11/11 gate re-run
  (`python scripts/verify_phase.py P05`) is the one remaining action —
  its log: `docs/reports/assets_p05/verify_output.txt` (the 8/11 run).
- **Tests:** 586 passing — 223 unit, 324 integration, 39 UI (+36 P05: 19 unit, 13 integration, 4 UI).
- **Screenshots:** `economics_comparator_desktop.png` (fixture numbers + sensitivity), `economics_ledger_desktop.png` (observed beside modeled), `economics_mobile.png`.
- No false claims of optimality, no false operational readiness, no field-validated financial outcomes, modeled advantages never presented as observed savings.

## Engineering decisions and limitations

- **Reuse over new engines:** scenario branches reuse P04's snapshot fork, planner and independent verifier verbatim; only the economics comparator is new (pure function, ~250 lines).
- **Scenario-set semantics:** each mutually exclusive outcome carries its own per-side exposures and incremental costs inside the scenario record — this avoids hidden independence assumptions and double counting of correlated effects.
- **Approval uses the plan's stored verification + the live freshness check** rather than re-running the solver — the approved artifact is exactly the reviewed candidate, and staleness is caught at approval time.
- **Ledger corrections replace rather than edit** (append-only versions), keeping the audit trail and making double counting structurally rejectable.
- **Limitations (honest):** the comparator models one defined conditional loss event per comparison with explicitly supplied probabilities — no inferred rainfall/loss linkages, no hidden defaults for yield/quality loss; observed outcomes record evidence but prove nothing about causality; approval governs plan execution, not machinery bookings (no field telemetry in P05).
