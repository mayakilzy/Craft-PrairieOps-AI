# Phase report — P04 harvest constraint planner

**Status:** READY_FOR_REVIEW
**Tested implementation revision:** `106e5b3` — https://github.com/mayakilzy/Craft-PrairieOps-AI/commit/106e5b3 (branch `p04-harvest-optimizer`, created from the approved P03 baseline `main` = `7fe0cb7`)
**Scope:** Master Plan P04 + ENGINES §3, CONTRACTS (plans API group, PlanSnapshot/Plan entities, plan.candidate.generated event), QA; fixture `planner_case.json` immutable.

## 1. What was built

| Component | Implementation |
|---|---|
| **Immutable snapshots** (B2) | `planner/snapshot.py` — `normalize_case` (explicit scenario records, the reference fixture shape) and `build_farm_snapshot` (live P02 resources/availability/tasks/storage + the **P03 contract** via `effective_window_eligibility`). Validation rejects negative/NaN numbers, out-of-range slots, duplicate ids, unknown disruption refs, travel ≥ slot. **Fail-closed unknowns**: absent travel/storage/haul/yield are recorded as UNKNOWN constraints that block execution-readiness — never silently treated as unrestricted capacity; storage/haul without a yield conversion stay unmodeled. Elapsed time is never scheduled (horizon must start in the future; expired windows excluded by effective eligibility). Data-driven default horizon = the earliest future AVAILABLE resource interval. |
| **Deterministic baseline** (B3) | `planner/engine.py::greedy_baseline` — task priority → earliest closing eligible window → matching machine (highest rate, stable id) and operator (stable id), split work across slots, one machine per task-slot, operator-hour budgets with setup share, storage/haul-aware capacities. |
| **Improvement engine** (B4) | Bounded deterministic **first-improvement local search** (no external solver, no randomness): SHIFT / REASSIGN / REMOVE+greedy-reinsert compound moves, every accepted candidate validated by the independent verifier. Lexicographic objective: weighted fulfilled acreage → supplied soft cost (machine/operator hourly costs, only when provided) → stable assignment signature. Honest solver metadata (name, version 1, status CONVERGED/TIMEOUT/ITERATION_LIMIT, iterations, moves, time limit, elapsed; `optimality_claimed: false` always). **Demonstrated improvement over greedy**: constructed case where greedy's earliest-slot myopia strands a task (80 ac / weighted 160 → search shifts work and fulfills 120 ac / weighted 200). |
| **Independent verifier** (B5) | `planner/verifier.py` — shares no code path with the planner; validates untrusted assignments against the snapshot alone: horizon/window eligibility, readiness, capability match (task–machine AND task–operator), availability, disruption slots, double booking (machine/operator/field-slot), operator hours, per-slot machine capacity with setup deduction, storage/haul tonnes via the explicit yield input. 21 structured violation codes; **unknown critical constraints block execution-ready claims** even when the schedule is otherwise feasible. |
| **Lifecycle & replanning** (B6) | `planner/lifecycle.py` — replan FORKS the immutable snapshot with typed changes (machine outages, operator unavailability, readiness changes, window changes, **performed acreage that is never scheduled again**, replacement machines/operators); plan diffs (added/removed/reassigned + remaining by task); data-driven outdated detection (captured task/machine/operator/window state versions + window eligibility vs live rows, mode change). Persistence: `plan_snapshots` + `plan_results` (immutable, versioned, parent lineage) via migration `p04_0001`; `plan.candidate.generated` events emitted transactionally. |
| **API + portal** (B7) | `POST /plans/generate` (FARM_DATA or CASE), `GET /plans`, `GET /plans/{id}` (schedule view, unmet reasons, solver + verification metadata, assumptions, unknowns, provenance), `POST /plans/{id}/replan` (typed changes + diff; parent marked outdated), `GET /plans/snapshots/{id}`. Org-scoped; `farm.read` / `farm.manage`. Farm portal **Harvest plan** tab: generate form, schedule table, totals vs greedy baseline, unmet reasons, honest solver card (no optimality claim), execution-readiness blocking list, outdated banner, replan form and diff view — responsive (375px checked). |

## 2. Verification (at `106e5b3`)

- `python scripts/verify_phase.py P04` at the tested commit `106e5b3` → **9/10 steps**: every behavioral step green (web typecheck/lint/build, **484 tests**, acceptance-p01…p04) with `backend-lint` failing on four lint-only findings (E402 imports in the screenshots script, one unused variable, one blind except, one exec-bit without shebang — zero behavior impact; the full test suite passed inside the same run). All four are fixed in the follow-up commit, where `ruff check` and `ruff format --check` over api/tests/scripts/migrations are fully clean; the acceptance and verify logs are published. Log: `docs/reports/assets_p04/verify_output.txt` (the true 9/10 run at `106e5b3`).
- Tests: **484 passed** (164 unit, 285 integration, 35 UI) — up from 423; +61 planner regressions, no weakened expectations (one latent fetch-race in the P03 stale-alert UI test fixed by waiting for data load).
- `bash scripts/acceptance_p04.sh` → **ALL CHECKS PASSED (51 checks)**: T01 fixture BASELINE 160/0 ac, per-slot ≤ 40, no conflicts; T02 outage 80/80 (F1 40, F2 40, no work in outage slots); T03 contractor restores 160/0 with no duplicate resources/operators/field-slots; T04 negative rate / unready field / capability mismatch / invalid window → structured rejections or honest unmet (READINESS_NOT_CONFIRMED, RESOURCE_UNAVAILABLE); T05 storage-capped feasible plan + constructed storage/travel overruns rejected by the independent verifier; T06 corrupted schedules (duplicate booking, negative area, out-of-range slot, double field-slot) rejected, honest timeout status, deterministic repeats, 25 randomized instances hold all hard constraints; T07 record work → plan outdated → replan fork with performed acreage excluded and the original snapshot byte-identical.
- P03 contract integration: only effectively execution-eligible confirmed windows grant scheduling (PUBLIC mode end-to-end 160 ac; UNAVAILABLE mode → NO_FEASIBLE_PLAN; legacy incomplete confirmations grant nothing); tenant isolation (farm B sees no farm A plans; operator read-only).
- Migration forward upgrade tested by every integration test (`p03_0007` → `p04_0001`); screenshots: desktop schedule, replan diff, mobile (docs/reports/assets_p04/).

## 3. Solver behavior, limitations and honest notes

- **Solver choice (partner note):** a transparent bounded local search instead of an external optimization library — the instances (slots × tasks × machines) are small, determinism and explainability matter more than provable optimality, and it adds zero dependencies. Optimality is never claimed (`optimality_claimed: false`); on budget exhaustion the result is the best **independently verified** feasible solution with an honest status.
- Improvement search is bounded (default 5 s / 2000 iterations) and converges quickly on the demo scale; large real instances may hit the cap and report TIMEOUT_FEASIBLE honestly.
- Storage model: horizon-total tonnage ≤ recorded STORAGE capacity, per-slot tonnage ≤ recorded TRANSPORT capacity, tonnage only via the explicit yield input — documented modeling choice.
- Travel/setup: single per-assignment deduction (conservative); operator time counts slot + setup.
- Execution readiness is intentionally hard to earn: all critical constraints modeled + verified + confirmed readiness + effective P03 windows. Demo fixture plans show NOT EXECUTION-READY with the blocking list (e.g. STORAGE_UNMODELED) — honest per ENGINES §3.1.
- No P05 economics, approval, booking or equipment control; plans are candidates only.
- Offline throughout; no new dependencies; no force-push; main untouched.

## 4. State update

- PROGRESS.json / PROJECT_STATE.md: P04 READY_FOR_REVIEW with revision, evidence paths and test totals.
- MODULE_MAP.md: planner module row; README: plans API group.
- Evidence published to `repo-info/Craft-PrairieOps-AI/P04/` with the updated HANDOFF_PROMPT.md.

**Owner/reviewer decision:** pending. P04 stops here — no merge, no P05.
