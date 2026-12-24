# Phase report — P03 review-02 final corrections

**Status:** READY_FOR_REVIEW
**Tested implementation revision:** `ae8845d` — https://github.com/mayakilzy/Craft-PrairieOps-AI/commit/ae8845d (branch `p03-signals`; this report and the state updates are one docs commit ahead on the same branch)
**Previous approved phase:** P02 (approved 2026-12-23, merged at `b5b4351`; `main` = `ac21c38`)
**Review being addressed:** ChatGPT independent review of the review-01 publication (`38b4fc0`, tested `c7e971a`) — decision **FINAL CORRECTIONS REQUIRED BEFORE APPROVAL**, four tasks. A narrow final closure pass on the same branch: no history rewrite, no merge, no P04 work, no module rewrite, no new dependencies, no live ECCC connector, no Master Plan or fixture changes.
**Scope:** review-02 Tasks 1–4 (operational rule version lifecycle; atomic confirmation and legacy window safety; source mode and operational evidence; remaining temporal evaluation leakage)

## 1. Response to each review task

### Task 1 — Operational rule version lifecycle

Implemented with minimal changes in `signals/router.py` (`create_rule`, `_rule`):

- **Superseded versions never grant new operational eligibility.** `create_rule` now deactivates every earlier active version of the same rule id when a new version is created (rows preserved for traceability, `active=false`). Evaluation with an **explicit superseded version** is a structured 422 `rule_not_active` that names the active version and tells the caller to re-request the current one; default selection always resolves to the latest active version. Confirmation revalidation already required the original rule to still be active (review-01), so evaluation and confirmation now enforce the same current-version rule.
- **Out-of-order version creation rejected through a documented policy**: versions of one rule id are created **sequentially** — the requested version must be exactly `latest + 1` (or 1 for a new rule id). Skipping ahead or re-creating an older slot yields 409 `rule_version_out_of_order` with `expected_next_version` in the details; creating an already-existing version keeps the existing 409 `rule_version_conflict`.
- **Organization isolation preserved**: every rule query (selection, exact load, deactivation update, invalidation) is org-scoped; a regression asserts farm B sees none of farm A's custom rules or windows (the seeded DEMO_R1 exists once per organization by design).
- **Historical assessments remain readable** — rows keep their rule id + version; the review-01 invalidation (`rule_updated` stale marker) still applies on supersession.
- Regression acceptance (as specified in the review): rule v1 with limit 0.30 → evaluate with precip 0.20 → ELIGIBLE candidates; create v2 with limit 0.10 → default evaluation now **rejects the stated conditions** (INELIGIBLE, `PRECIP_ABOVE_LIMIT`); explicitly requesting v1 → 422 `rule_not_active` (details `active_version: 2`) — **no confirmable operational window exists under v1** (its candidates were invalidated on supersession); v1 remains in `GET /signals/rules` with `active: false`; v2 active. Plus the out-of-order 409 and the org-isolation test.

### Task 2 — Atomic confirmation and legacy window safety

- **Atomic compare-and-set.** After the read-only validations and revalidation, the confirmation now claims the source assessment with a single conditional `UPDATE … WHERE id = :id AND org_id = :org AND state_version = :expected AND stale = false` (values: `stale=true, stale_reason='window_confirmed', state_version = state_version + 1`). Exactly one concurrent request matches (rowcount 1); the claim, the confirmed row and the `signal.window.confirmed` event commit **in one transaction**. This reuses the P02 principle ("the database boundary decides the race") one step further than the P02 in-memory version check, which the review flagged as insufficient here.
- **The loser receives an explicit conflict or stale-assessment rejection**: rowcount 0 → 409 `window_version_conflict` ("a concurrent confirmation won or the row was invalidated"); if the loser's read phase happens *after* the winner committed, it instead sees the stale row and gets the 422 `confirmation_rejected` stale rejection — both honest, both tested.
- **Real concurrency regression**: two TestClients on one app, a `threading.Barrier` releasing both confirmations of the same assessment + expected version simultaneously — asserts exactly one 200, one 409/422, exactly one USER_CONFIRMED row for the source assessment, and the source superseded exactly once. Stress-run 10/10 in isolation plus full-suite runs.
- **Legacy pre-p03_0007 rows.** Chose the **effective eligibility guard** (no new migration — clearest behavior for existing databases and the P04 consumer): a user-confirmed row surfaces as execution-ready only when its confirmation provenance is **complete** (confirming user, confirmation time, source assessment id). Rows written by the pre-review-01 endpoint (`execution_ready=1`, NULL confirmation columns — exactly the shape a forward-migrated p03_0006 database has) remain readable historical records and never become authoritative. Regression inserts such a row (future bounds, ELIGIBLE, flag set, no metadata) and asserts both the API listing (`execution_ready: false`, `eligibility_reasons` contains `incomplete_confirmation_provenance`) and the shared check directly. Schema unchanged, so ORM and migration metadata stay consistent.

### Task 3 — Source mode and operational evidence

- **Small shared effective-eligibility check**: new `signals/eligibility.py` — `effective_window_eligibility(row, *, now, mode, signal_origin)` returns `{execution_ready, expired, reasons}` and gates the stored flag on: provenance USER_CONFIRMED + result ELIGIBLE + flag set + **complete confirmation provenance** (Task 2) + not stale + not time-expired + **signal-origin compatibility with the configured mode**. The API listing (`_window_row`/`list_windows`/confirm/hypothetical responses) uses it, exposes `eligibility_reasons`, and P04 will import it instead of trusting the boolean.
- **Mode compatibility semantics**: a synthetic-derived window is never public operational readiness and vice versa; **UNAVAILABLE grants nothing** (its cached rows are not current operational evidence); windows resting on **no signal at all** (readiness-only rules) are mode-independent by construction. Cached samples, their actual timestamps, retrieval status and original provenance remain fully visible in `/status`, `/current`, `/history` — unchanged.
- **Decision signals are mode-scoped**: `_decision_signals()` returns quality-acceptable candidates of the mode's own origin only (UNAVAILABLE → none), so synthetic samples can never serve as public operational evidence.
- **Per-slot covering selector** (the practical gap the review anticipated): evaluation and confirmation revalidation now resolve, **for each slot / the confirmed bounds**, the candidate that *fully covers* it (issued ≤ now, not expired with the same `>=` boundary as the engine, `valid_from ≤ slot_start`, `slot_end ≤ valid_to`), preferring better quality, then the newest issuance, then a stable id tie-break — a small deterministic selector, no forecasting subsystem. When no candidate covers a slot, the ambient latest cached sample is used so the slot is honestly **STALE** (data exists, does not cover) rather than MISSING; with no candidates at all (UNAVAILABLE) the slot is MISSING. Each stored assessment row cites the signal that covers its own slot.
- Regression acceptance (as specified): 1) confirm a valid window under SYNTHETIC (execution-ready true); 2) reopen the same database under PUBLIC mode; 3) the historical confirmation **remains traceable** (confirmed-by/at/source links intact) but is **not execution-ready**, with `signal_origin_incompatible_with_mode` in the reasons; 4) UNAVAILABLE mode with a cached, not-yet-expired signal; 5) cached data stays visible with the honest synthetic source label and provenance, evaluation yields only UNKNOWN slots (SIGNAL_MISSING) and a confirmation attempt is rejected (no covering decision signal); 6) valid public-origin data tested separately — ingested PUBLIC signal → evaluation ELIGIBLE → confirmation execution-ready (origin matches mode). A unit-level matrix covers all mode × origin combinations, plus a two-consecutive-hourly-signals test showing each slot judged on its own covering sample.

### Task 4 — Remaining temporal evaluation leakage

- **Enforced cutoff**: `chronological_split` now additionally requires `max(train event_time) < min(holdout issued_at)` — every training label must have been observable **strictly before** the earliest holdout forecast issuance (conservative: equality counts as leakage). This is the review's counterexample: train labels to 09-04 with a holdout forecast issued 09-03 can no longer pass as a valid forecast backtest.
- **Structured results, never silent**: an explicit-count violation raises `InvalidSplit` → `run_baseline` returns the structured INSUFFICIENT_DATA result (`invalid_split: true`, reason quoting both timestamps) — no 500. **Default splits never silently permit leakage**: boundary records are absorbed into training until the split is chronology- *and* leakage-free; when the data cannot support any leakage-free default split (e.g. all forecasts issued up front), that is also reported as a structured invalid-split result.
- **Everything preserved**: model identity, data lineage (fixture sha256 / inline records sha256) and partition information — the split record now additionally carries `label_cutoff`, `earliest_holdout_issued_at` and `leakage_free: true`.
- **The immutable fixture still reproduces exactly**: train rate 0.5, Brier 0.25, 4 train / 2 holdout — the fixture's holdout issuance (09-05T13) is after its last training event (09-04T14), so it passes the new gate unchanged (verified by the untouched fixture test and acceptance T04).
- Regressions: the counterexample via unit split + `run_baseline` + the real API; a valid chronological forecast split completing with the cutoff recorded; the leaky-default rejection; the fixture numbers.

## 2. Changes and engineering choices

| Path/module | What changed and why |
|---|---|
| `api/app/modules/signals/eligibility.py` (new) | The shared effective-eligibility check P04 (and every read path) consumes instead of the stored boolean; pure function over row + now + mode + signal origin |
| `api/app/modules/signals/router.py` | Sequential rule-version policy + supersession in `create_rule`; `rule_not_active` rejection in `_rule`; `_decision_signals` (mode-scoped candidates) + `_select_covering_signal` (deterministic per-slot selector); per-slot selection in `evaluate` (each stored row cites its covering signal, ambient-latest fallback keeps honest STALE classification); confirmation revalidates on the covering signal and claims the source row with an atomic compare-and-set; `_window_row` uses the shared check with `eligibility_reasons`; `list_windows` resolves signal origins in one batch and reports the mode |
| `api/app/modules/signals/engine.py` | `evaluate_window` gains the injectable `signal_for_slot` hook (selector per slot, ambient fallback when it returns None) — the engine stays pure and clock-free |
| `api/app/modules/signals/evaluation.py` | The issued-at training cutoff in `_boundary_violation` (plus timestamp coercion for direct callers); default-split absorption extended to the leakage rule; split record carries the cutoff fields |
| `tests/unit/test_signals_engine.py`, `tests/integration/test_signals_api.py` | 25 new regressions: 14 unit (eligibility matrix, selector hook, cutoff) + 11 integration (rule lifecycle flow, out-of-order, isolation, real concurrent confirmation, legacy row, mode switch, UNAVAILABLE, public-origin path, per-slot span, API cutoff ×2) |

Engineering choices worth noting:

- **Effective guard instead of a migration for legacy rows** (Task 2 offered either): the migrated shape of a pre-p03_0007 confirmed row is simply NULL confirmation columns; gating on provenance completeness handles every such database with zero schema churn and gives P04 one uniform rule. No migration was added, so the forward-upgrade requirement does not apply (the existing p03_0007 upgrade path remains covered by every integration test).
- **Loser-outcome tolerance in the concurrency test**: the losing confirmation may arrive at the row before or after the winner commits; it then receives either the 409 compare-and-set conflict or the 422 stale rejection. Both are the review's "explicit conflict or stale-assessment rejection" — the invariant under test is that exactly one confirmed window exists.
- **Mode compatibility is origin-based, not signal-id-based**: the effective check needs only the row's signal origin (resolved in one batch at listing time), so it stays a cheap pure function P04 can reuse without joins.
- **UNAVAILABLE yields SIGNAL_MISSING rather than a new reason code**: no decision-usable signal exists in that mode, which is literally what MISSING asserts; the source-state fields carry the honest "cached, retrieval failed" story.

## 3. Verification

Cumulative, at tested commit `ae8845d` (branch `p03-signals`):

- `python scripts/verify_phase.py P03` → **exit 0, 9/9 steps** (backend lint + format, web typecheck + lint + build, full test suite, acceptance-p01, acceptance-p02, acceptance-p03). Log: `docs/reports/assets_p03/verify_output_review02.txt`.
- Tests: **423 passed** (125 unit, 266 integration, 32 UI) — up from 398; the 25 additions are the review-02 regressions, no existing expectation changed.
- Acceptance: `bash scripts/acceptance_p03.sh` → exit 0, **P03 ACCEPTANCE: ALL CHECKS PASSED** (T01–T06). Log: `docs/reports/assets_p03/acceptance_output_review02.txt`; acceptance-p01 (35/35) and acceptance-p02 (72/72) re-ran green inside verify_phase.
- Fixtures: `signals_case.json` baseline still computes 0.5 / 0.25 / 4 / 2 under the new cutoff; all four window cases still pass verbatim.
- No UI file changed in this pass (the panel already renders the API's effective `execution_ready`), so per the review's instruction no screenshots were regenerated; the review-01 screenshots remain accurate evidence.
- Offline throughout; no new dependencies; no force-push; `main` untouched at `ac21c38`; the published commit contains exactly the tested implementation (six files, +1191/−47, verified by `git show --stat` against the verified working tree).

## 4. Limitations and risk

- Same honest limits as review-01: no live public connector (ECCC MSC GeoMet remains the documented candidate, manual ingest the authorized offline path); the evaluation demonstrates pipeline mechanics on synthetic labels, not agronomic validity; refresh invalidation is org-wide; the remaining Dependabot alert (#1, moderate) is a separate maintenance follow-up (local pip-audit/npm audit clean).
- The per-slot selector considers the newest 50 decision-quality candidates per variable (documented practical ceiling); deeper history falls back to ambient-STALE classification rather than erroring.
- Mode compatibility is enforced at read/decision time (effective check), not by rewriting stored rows when the mode flips — by design: history stays intact and P04 sees one consistent verdict function.
- Not blocked. Requesting final re-review; P03 returns to READY_FOR_REVIEW and stops — no merge, no P04.

## 5. State update

- PROGRESS.json: P03 review_iterations gains iteration 2 (this pass, corrective revision `ae8845d`); evidence paths for review-02; test totals updated.
- PROJECT_STATE.md: header + a compact review-02 corrections section; latest validation numbers refreshed.
- MODULE_MAP.md: signals module row describes the eligibility module, rule lifecycle, mode-scoped selector and atomic confirmation.
- Evidence published to the documentation repository under `Craft-PrairieOps-AI/P03/review-02/` with the updated secret-free `HANDOFF_PROMPT.md` at the project root there.

**Owner/reviewer decision:** pending.
