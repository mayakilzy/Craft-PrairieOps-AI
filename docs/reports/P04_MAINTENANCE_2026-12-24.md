# P04 pre-merge maintenance — corrective report (conditional approval)

**Status after maintenance:** ready for merge — P04 CONDITIONALLY APPROVED conditions met
**Tested implementation revision:** `0a68853` (branch `p04-harvest-optimizer`, on top of the reviewed review-01 `15f565e`/docs `8ee9bdd`)
**Scope:** the four targeted maintenance items only — no solver replacement, no new infrastructure, no P05 work.

## Maintenance A — Partially elapsed slots

- **Explicit temporal guard.** `build_farm_snapshot()` no longer relies on window expiry alone: a slot whose start has already passed (`slot.start < now`) is excluded from every task's eligible slots — a started slot cannot be executed at its original full capacity. The confirmed window may still be valid at 14:30 for the 14:00–15:00 slot; the guard excludes the slot anyway (excluding the started slot entirely is the accepted P04 policy).
- **Reconciled snapshots and hypothetical overrides.** The guard applies to the live recapture, and `_clip_started_slots()` re-applies it after any hypothetical `window_changes` override — a scenario override listing a started slot cannot resurrect it. CASE replay keeps its explicitly historical timeline (regression: a past-dated CASE still normalizes and solves).
- **Horizon-tied freshness.** Elapsed-time outdated detection now uses the plan's own scheduled slots (threaded from the plan result through `_refresh_outdated`): a plan is time-outdated when a slot WITH SCHEDULED WORK has started, or when the whole horizon has elapsed — not when the wall clock crosses an unrelated boundary. Regression: a plan whose work sits in slots 2–3 stays current at 13:30 (past the old capture-time boundary, before the horizon) and goes outdated only once slot 2 starts.

## Maintenance B — Repeated replan reconciliation

- **Unresolved real changes carried forward.** `reconcile_with_live()` reads the parent chain's compact fork record. Outages/unavailability that P02 does not reflect yet are re-applied to the recapture (`carried_unresolved_changes` in the explicit reconciliation record) — a third plan can neither resurrect excluded work nor silently restore an unavailable resource. Once P02 carries the availability record, the recapture already excludes those slots and nothing is carried (no double application).
- **Performed-work chain algebra.** The parent candidate's still-unrecorded manual reduction (`newly_subtracted_ac`) is carried: `R = parent_candidate_remaining + pending − live_remaining` is what P02 recorded since the candidate; only `max(pending, supplied) − R` is subtracted (capped at the live remaining). When P02 subsequently records the work, `R` resolves the carried claim — no double subtraction; when it does not, the manual reduction persists — no resurrection.
- **Honest references.** `performed_ac` keys referencing an unknown task are rejected with a structured 422; references to tasks that no longer exist as schedulable work (completed in P02) are explicitly accounted in `accounted_task_refs` instead of being silently dropped.
- **Scenario assumptions retained until explicitly removed.** A parent scenario's hypothetical changes keep applying through the chain (and the scenario labels persist), so a scenario chain never silently converts into an operational plan. The explicit removal is the documented `discard_scenario_changes` replan flag.
- **Three-plan chain regression** covers: original plan → manual performed + outage not in P02 → another change; the third plan carries both unresolved facts; a fourth replan after P02 records the work subtracts nothing twice. All snapshots remain immutable (byte-identical parent snapshots asserted in the existing regressions).

## Maintenance C — Reachable but honest operational readiness

- **Explicit haul throughput.** `POST /plans/generate` accepts a validated `haul_capacity_tonnes_per_slot` (positive float) — the input propagates through snapshot capture, `build_params` and recapture (freshness keeps it), with the provenance "explicitly supplied per-slot haul throughput". Without it, TRANSPORT vehicle capacity is still never silently per-slot throughput.
- **Confirmed usable storage.** `usable_storage_tonnes` supplies the confirmed free capacity ("explicitly supplied usable (free) storage capacity"); the nominal-tonnage path keeps its recorded assumption and provenance.
- **Reachability demonstrated.** A fully specified, current, verified FARM_DATA candidate (confirmed windows, READY tasks, explicit yield/storage/haul/travel inputs) reaches `execution_ready: true` with no unknowns and no blocking reasons — while every missing input still blocks, supplied assumptions carry their provenance, synthetic CASE scenarios remain `CASE_SCENARIO_NOT_OPERATIONAL`, and the demo context stays explicitly labeled on the plan (`provenance.demo`), separate from the operational-readiness semantics. (In the seeded demo environment the plan is demo-labeled; the verifier has no demo branch — readiness means the same for a real org.)

## Maintenance D — Final verifier and solver honesty

1. **Unrounded acreage totals.** The verifier accumulates per-task acreage raw (assignments are 2-decimal) and compares against `remaining + 1e-9` — over-completion can no longer hide behind per-step rounding (regression: two 20.005 ac assignments against 40 ac remaining are rejected). The engine's reported totals also accumulate raw and round only for display.
2. **Invalid baseline never exposed as valid.** When the greedy baseline fails independent verification, the published `baseline` block is the verified empty fallback (verified, 0 ac) and the invalid state is preserved separately as `baseline_invalid_diagnostics` (its verification violations and totals) plus `solver.baseline_invalid_reasons` — downstream economic comparison can never consume an invalid baseline.
3. **Honest TIMEOUT.** After each improvement iteration the deadline is re-checked: expiry inside the lazy move generator (no further move yielded) or during reinsertion now reports `TIMEOUT`, not `CONVERGED` (regressions: a generator that dies mid-enumeration, and a second iteration that dies after an accepted move).

## Verification

- Full suite and the official gate `python scripts/verify_phase.py P04` (exit 0, 10/10 steps) at the exact tested SHA: `docs/reports/assets_p04/verify_output_maintenance.txt`.
- Reference outcomes preserved: BASELINE 160/0, OUTAGE 80/80 (F1 40 / F2 40), CONTRACTOR 160/0; original snapshots immutable; no optimality claims.
- New maintenance regressions: 10 unit (`tests/unit/test_planner_engine_maintenance.py`) + 10 integration (`tests/integration/test_planner_maintenance.py`).
- Two existing 10-step replan expectations were updated to the Maintenance-A semantics (a started slot is excluded — the honest result in that scenario is NO_FEASIBLE_PLAN with the outage and completed acreage still respected); the assertions remain strictly stronger.

## Engineering decisions

- The chain bookkeeping reuses the snapshot's existing fork/reconciliation records — no new event framework, no new tables.
- `performed_ac` keeps its "work since the parent plan" meaning; the carried pending resolves against P02 recordings through the closed-form `R` above rather than persistent per-task ledgers.
- The demo-context demonstration runs in the seeded demo environment and is explicitly labeled; no verifier change was needed for the demo/real distinction.
