# P04 review-01 — corrective round report

**Status after corrections:** READY_FOR_REVIEW
**Tested implementation revision:** `15f565e` (branch `p04-harvest-optimizer`, on top of the reviewed `3f22bec` / tested base `106e5b3`)
**Scope:** the six review tasks only — no redesign, no OR-Tools, no new services, no new dependencies.

## Response to each review task

### Task 1 — Live farm snapshot normalization

- **Canonical disruption structure.** `_covered_slots()` now emits the one canonical form `{"resource_type", "ref", "slots": [int, …], "cause"}` — the same list-based shape the case path produces and the engine/verifier consume. Farm-captured outages are grouped per cause (e.g. `slots: [1, 2]` for one outage interval). Verified end-to-end: a real P02 `UNAVAILABLE` record yields a snapshot disruption preserving `ref`, `cause` and `slots`, the API never returns 500, and no assignment books the unavailable machine/operator in an affected slot.
- **Horizon alignment.** `_align_forward()` (new) aligns any explicit start **forward only** to the next midnight-based slot boundary — 14:10 with 60-min slots becomes 15:00, never 14:00; an already-aligned start is unchanged; non-hourly slots (45 min) are aligned from midnight, not from the hour, and behave identically (regression included). When no future availability interval exists, the default falls back to the next boundary from `now` (honest no-window plans still generate). Elapsed starts remain rejected (`horizon_start must be in the future`) except for the internal replan recapture, which must be able to look at a partially elapsed horizon (see Task 4).
- **Conservative partial overlap.** A slot counts as available only when FULLY covered by an `AVAILABLE` interval; any overlap with an `UNAVAILABLE` interval removes it. Regression: a 90-minute availability covers slot 0 fully and slot 1 partially → only slot 0 is schedulable. (P02 itself refuses overlapping intervals per resource — the honest outage flow is delete-then-post, which the tests exercise.)
- **Verifier independence preserved.** The verifier reads disruptions from the immutable snapshot only; it never touches the planner's mutable booking state.

### Task 2 — Field-level conflicts and independent verification

- **Field-identity booking key.** Both the engine (`_State.field_slot_taken`) and the independent verifier now key the one-machine-per-field-slot rule on `(field_ref, slot)`, not on task identity. Counterexample regression (one field, two tasks, two machines, two operators, same eligible slot): the engine keeps one machine per field-slot and the corrupted double-field assignment is rejected with `FIELD_SLOT_DOUBLE_MACHINE` naming both tasks and machines.
- **Strict assignment quantities.** `area_ac` must be a real finite positive number: NaN and ±infinity → `NON_FINITE_AREA`; booleans and nonpositive → `NONPOSITIVE_AREA` (previously NaN slipped through `area <= 0`).
- **Timestamp consistency.** Provided `slot_start`/`slot_end` must equal the canonical bounds of the assignment's slot index → `SLOT_TIME_MISMATCH` (garbage strings and mismatched times both rejected; canonical timestamps accepted).
- **Rounding budgets.** Per-assignment capacities and areas are floored at 0.01 ac so a rounded capacity never exceeds the actual machine, storage or haul budget; storage/haul budgets track raw floats internally (rounded only for reporting) — no intermediate rounding can create false feasibility. Regressions with fractional rates (33.3333 → 33.33/slot), a fractional storage budget (100.005 t) and a fractional haul budget (66.666 t).
- **Verified baseline before incumbent.** `solve()` independently verifies the greedy baseline before it becomes the incumbent; on failure the incumbent falls back to the trivially-verified empty schedule and `solver.baseline_invalid_reasons` names the violations (regression via a monkeypatched broken baseline). An invalid schedule is never published.

### Task 3 — P03 operational eligibility and honest provenance

- **Rule-aware windows.** Each confirmed window now resolves its `OperationRule` (org-scoped, current-ACTIVE version). A window authorizes a task only when the rule's **operation matches the task's operation** and its **crop scope matches the field's crop** (or `*`). Superseded rule versions (a newer active version exists) and deactivated rules authorize nothing. The approved `effective_window_eligibility` evaluator is still the sole gate for provenance/staleness/expiry/signal-origin — no duplication.
- **Live context respected.** Archived fields are skipped transparently (`skipped_tasks` with `FIELD_ARCHIVED`); unknown task readiness never defaults to READY (it blocks scheduling with `READINESS_NOT_CONFIRMED`); windows already carry current confirmed readiness via the P03 contract.
- **Feasibility ≠ operational readiness.** A fully specified synthetic CASE can be `verified: true` but is **never** `execution_ready` — the verifier gates operational readiness to live `FARM_DATA` and adds `CASE_SCENARIO_NOT_OPERATIONAL` to the blocking list. Caller-supplied provenance labels cannot elevate a scenario: the snapshot's `source` is set by the server, never by the request body.
- **Honest storage/transport.** Nominal recorded STORAGE tonnage is used as the usable budget only with an explicitly recorded assumption ("nominal recorded STORAGE tonnage treated as free capacity — occupied tonnage is not tracked"); TRANSPORT vehicle capacity is **never** silently per-slot throughput — haul stays `HAUL_UNMODELED` with the interpretation stated, unless explicitly supplied. Without a yield conversion both stay unmodeled.
- The three reference fixture results are unchanged (see verification below).

### Task 4 — Freshness and replanning semantics

- **Compact freshness.** Each snapshot stores canonical per-component digests (`tasks`, `machines`, `operators`, `disruptions`, `windows`, `storage`) computed from the same normalization code. `detect_outdated()` **recomputes a fresh capture with the same build parameters** and names every component that drifted — covering resource availability additions/changes/deletions, storage changes, field/readiness/task changes, window/rule eligibility and newly relevant inputs within the planning scope — plus specific `state_version` drift, `elapsed_scheduled_slots` (a plan is time-fresh only until the end of the slot containing its capture time) and signals-mode changes. No event-processing framework was introduced.
- **FARM_DATA replans reconcile with the live farm.** `reconcile_with_live()` recaptures the current P02 remaining acreage and live availability with the parent's build parameters, revalidates the P03 windows (expired windows drop elapsed slots automatically), and reconciles performed acreage: caller-supplied `performed_ac` is interpreted as work since the parent; the part **already recorded in P02** is never subtracted twice (`newly_subtracted = max(0, supplied − recorded_since)`), and newly recorded P02 completion is always respected via the live remaining. Real typed changes (outages, operator unavailability) apply directly; **hypothetical** typed changes (readiness/window overrides, replacement machines/operators) are recorded as `scenario_assumptions` and block operational readiness — a stale parent forked for historical review or what-if analysis can never become a fresh operational plan merely by being forked.
- **Execution-readiness honesty.** API responses expose the **effective** `execution_ready` (stored ∧ not outdated) with `execution_ready_suppressed_by_outdated`; outdated plans never return an unqualified `true`. The UI already renders the outdated banner and the effective badge.
- **Ten-step regression** (all steps asserted): 160-ac plan → 40 ac recorded through P02 → real availability change (honest delete-then-post) → clock advanced so slot 0 elapsed → replan → the candidate schedules only slot 1 (40 ac: no completed acreage or elapsed slots rescheduled, the live outage in slots 2–3 respected) → the original snapshot is byte-identical → the candidate is honestly fresh (not outdated) and not execution-ready (unknowns named) → repeating the identical replan subtracts nothing further. CASE replans keep the pure immutable fork (outage variant reproduces 80 ac exactly like the reference fixture).

### Task 5 — Bounded search and deterministic improvement

- **Meaningful deadline.** A single cooperative `_Deadline` bounds baseline construction, lazy move enumeration and post-move reinsertion — not only the outer loop.
- **Lazy moves.** `_candidate_moves()` is a generator: no eager large move list is constructed when the budget dies mid-enumeration.
- **REASSIGN release-first.** The pre-filter now releases the assignment's own booking when evaluating a target: a machine currently booked by this very task in this slot — including the assignment's own machine — is a valid target, enabling the same-machine operator swap. Demonstrated regression: greedy parks a HARVEST task on the only operator who can also SPRAY; the search reassigns it to a second operator (same machine) and frees the scarce one — 40 → 80 ac.
- **Tie-break direction corrected.** The objective is compared as tiers `(weighted acreage, −soft cost)` maximized first; on equal tiers the **smallest** stable assignment signature wins (previously the tuple comparison preferred the largest signature — inverted). Equal-objective scenarios now converge to one canonical schedule (regressions: symmetric machines/operators → stable-first pair; earliest slot; repeated runs identical).
- **Objective priorities preserved** (supplied soft cost only when provided; weighted acreage dominates).
- **Structured unmet explanations.** The constructors record why work went unmet; reasons name the identified blocker — `STORAGE_TONNES_LIMIT`, `HAUL_TONNES_LIMIT` (including the positive-capacity-capped case, not only exhausted budgets), `OPERATOR_HOURS_EXHAUSTED`, `NO_CAPABLE_MACHINE/OPERATOR`, `MACHINE_CAPACITY_COMMITTED`, `TIME_BUDGET_EXHAUSTED` — falling back to `RESOURCE_UNAVAILABLE` only when nothing was identified.
- **Malformed records stay structured.** Non-dict task/machine/operator/disruption entries, non-list collections and malformed replan bodies all raise `SnapshotInvalid` → HTTP 422 `invalid_input` (regressions included).
- **Preserved demonstrations:** the improvement case still goes 80 → 120 ac, and no optimality is ever claimed.

### Task 6 — Final verification and delivery

- Clean setup performed from the remote refs (`3f22bec` → corrective commit), migrations upgrade forward (`p03_0007 → p04_0001`, exercised by every integration test).
- **Official gate:** `python scripts/verify_phase.py P04` → **exit 0, 10/10 steps** at `15f565e` (backend lint + format, web typecheck + lint + build, full tests, acceptance-p01…p04). Log: `docs/reports/assets_p04/verify_output_review01.txt`.
- **Tests: 530 passed** (194 unit, 301 integration, 35 UI) — up from 484; **+46 focused review-01 regressions** (30 unit in `tests/unit/test_planner_engine_review01.py`, 16 integration in `tests/integration/test_planner_review01.py`). Cumulative P00–P03 regressions preserved; original P04 acceptance scenarios preserved.
- **Acceptance: 52 checks ALL PASSED** — the three reference outcomes unchanged (BASELINE 160/0 ac with ≤40 ac per slot and no conflicts; OUTAGE 80/80 with F1 40 / F2 40 and no work during the outage; CONTRACTOR 160/0 without duplicates), plus the negative-rate check now isolated: an otherwise-valid input whose only defect is the rate is rejected specifically with `rate_ac_per_h must be positive`.
- Two existing expectations were updated, both to name the review-mandated precise reason codes instead of the previous generic fallback (`NO_CAPABLE_MACHINE` for a capability mismatch in one unit test and the acceptance script) — no assertion was weakened; each now asserts a stronger, more specific fact.
- Screenshots regenerated (schedule, replan diff, mobile) — the planner's visible honesty presentation changed (effective execution readiness, scenario blocking reasons).

## Engineering decisions and trade-offs

- **Fingerprint freshness instead of an event framework:** recomputing the capture with the stored build parameters reuses the exact normalization code, cannot drift from it, and names the stale component — at the cost of a recapture query on plan reads (acceptable at this scale; a future phase can subscribe to domain events if read volume grows).
- **`performed_ac` semantics fixed as "work since the parent plan":** this is the only interpretation that satisfies both "never subtract twice" and "never ignore newly recorded work" without inventing a per-plan bookkeeping table.
- **REASSIGN scope widened to same-machine operator swaps:** the review's release-first requirement exposes exactly this move class; the additional candidates stay bounded by the same deadline and lazy enumeration.
- **Remaining limitations (unchanged in kind):** the search is a bounded local search — optimality is never claimed; travel/setup remains a single per-assignment deduction; operator-time accounting counts slot + setup conservatively; storage uses nominal tonnage under the recorded assumption because P02 does not track occupied tonnage.

## Evidence

- Verification log: `docs/reports/assets_p04/verify_output_review01.txt` (10/10, exit 0)
- Acceptance log: `docs/reports/assets_p04/acceptance_output_review01.txt` (52/52)
- Screenshots: `planner_schedule_desktop.png`, `planner_replan_diff_desktop.png`, `planner_mobile.png`
- Published under `repo-info/Craft-PrairieOps-AI/P04/review-01/` with PROGRESS.json, PROJECT_STATE.md, MODULE_MAP.md and HANDOFF_PROMPT.md updated.

**P04 remains READY_FOR_REVIEW; no merge into main, no P05 work.**
