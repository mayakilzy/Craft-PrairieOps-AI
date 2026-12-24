# Phase report — P03 review-01 corrective iteration

**Status:** READY_FOR_REVIEW
**Tested implementation revision:** `c7e971a` — https://github.com/mayakilzy/Craft-PrairieOps-AI/commit/c7e971a (branch `p03-signals`; this report and the state updates are one docs commit ahead on the same branch)
**Previous approved phase:** P02 (approved 2026-12-23, merged at `b5b4351`; approval record `docs/reports/P02_APPROVAL_2026-12-23.md`)
**Review being addressed:** ChatGPT independent source review of `839a8c88d95fd02feb1fdabb0dac8d55faa4a2d8` — decision **CHANGES REQUIRED BEFORE APPROVAL**, six tasks. Architecture accepted; this is a focused corrective pass on the same branch, no history rewrite, no P04 work, no merge.
**Scope:** P03 review-01 Tasks 1–6 (window eligibility and temporal coverage; authoritative confirmation; unified readiness/signal change handling; public ingest normalization; chronological evaluation gaps; state consistency and minimal interface)

## 1. Response to each review task

### Task 1 — Window eligibility and temporal coverage

All six bypass/coverage defects closed in `signals/engine.py` and `signals/router.py`:

- **Stale/missing required signals never grant eligibility, even with freshness checking disabled.** The rule now exposes `signal_required()`: a rule requires its signal when it consumes the signal value (a precip limit is set) or explicitly demands freshness. For a required signal, MISSING and STALE both yield UNKNOWN with `SIGNAL_MISSING`/`SIGNAL_STALE` reasons — under either value of `freshness_required`. The flag only widens which rules may run *without* a signal at all (a readiness-only rule with no precip limit and no freshness demand is not blocked by a missing signal, and says `SIGNAL_NOT_REQUIRED`); it can never bypass the gate for a signal the rule itself decides on. Regression: unit `test_missing_signal_with_freshness_disabled_is_unknown`, `test_stale_signal_with_freshness_disabled_is_unknown`; integration `test_stale_signal_with_freshness_disabled_never_eligible`, `test_missing_signal_with_freshness_disabled_never_eligible` (both assert zero ELIGIBLE slots in the old bypass scenario).
- **Unknown or unconfirmed readiness never grants harvest execution eligibility.** `NOT_READY` → INELIGIBLE (unchanged); `UNKNOWN` (or any non-READY status, i.e. unconfirmed) → UNKNOWN with `READINESS_UNKNOWN` under **both** values of `requires_confirmed_readiness` — previously the disabled flag let UNKNOWN readiness fall through to ELIGIBLE. Regression: unit `test_unknown_readiness_with_confirmation_disabled_is_unknown`.
- **Hypothetical evaluation preserved** exactly as before: explicit assumptions, `MANUAL_ASSUMPTION` provenance, `execution_ready=false` (fixture window case 3 and P03-T03/T03 tests unchanged).
- **A signal must cover the complete slot.** `_signal_state_for` requires `valid_from <= slot_start AND slot_end <= valid_to` (complete coverage); mere overlap now classifies as STALE. Regression: unit `test_partial_coverage_is_not_fresh`.
- **Future-issued signals are not fresh evidence.** `issued_at > now` → STALE in the engine, and in the API read path (`_signal_freshness`) so `/current` never presents a future-issued row as current evidence. Regression: unit `test_future_issued_signal_is_not_fresh_evidence`; integration `test_future_issued_signal_is_not_current_evidence`.
- **Expiry boundary semantics unified** between engine and API: both treat `now >= expires_at` as stale (the engine previously used strict `>`). Regression: unit `test_expiry_boundary_at_expires_time_is_stale`.
- **Final slot clipped to the requested window end.** `evaluate_window` computes `slot_end = min(slot + step, window_end)`; no result ever claims time beyond the request. Regression: unit `test_final_slot_clipped_to_window_end`; integration `test_final_slot_clipped_to_requested_window_end` (asserts max stored slot end equals the requested end exactly).
- **Malformed or unreasonably large windows rejected with structured errors and a documented slot limit.** `MAX_SLOTS = 480` (documented in the engine: 20 days hourly / 5 days at 15-minute granularity); `WindowError` (ValueError subclass) is raised for start-not-before-end, non-positive slot size and slot-count overflow, and translated by the router into a structured 422 `window_invalid` envelope — never a 500. Regression: unit `test_too_many_slots_raises_window_error`, `test_malformed_window_raises_window_error`; integration `test_unreasonably_large_window_rejected_with_structured_error`.
- **Rule crop/operation scope enforced.** `EvaluateBody` gains `operation` (default HARVEST); `_require_rule_scope` rejects a rule whose operation differs from the requested operation (422 `rule_not_applicable`) and whose crop list does not include the field's crop (wildcard `*` allowed). The same check runs at confirmation (against the original rule) and hypothetical evaluation. Regression: unit `test_rule_scope_matching`; integration `test_rule_crop_scope_enforced` (WHEAT-only rule vs CANOLA field), `test_rule_operation_scope_enforced`.

### Task 2 — Window confirmation authoritative and traceable

`POST /signals/windows/confirm` was redesigned; it no longer accepts free-form `field_ref/start_at/end_at` and **never assigns ELIGIBLE or execution_ready without validation**:

- The body confirms **one specific authorized assessment**: `assessment_id` + `expected_state_version` (optimistic concurrency). Unknown id (or another org's) → 404; version drift on a non-stale row → 409 `window_version_conflict`; a stale row is rejected 422 `confirmation_rejected` *before* the version check so the caller learns to re-evaluate rather than blindly retry.
- **Rejections for every bypass the review listed**: stale/obsolete (422, with the stale reason), hypothetical (422 — only FORECAST_CANDIDATE provenance is confirmable), ineligible/unknown result (422, with the stored reasons), hard-closed (the stored closure re-applies during revalidation → INELIGIBLE → 422), expired window (slot end in the past → 422), original rule deleted or deactivated (422). **A blocked period can never become an eligible window through confirmation alone** — regression: integration `test_hard_closed_period_cannot_be_confirmed_eligible`.
- **Revalidation of current inputs**: the exact original time bounds are re-evaluated with the original rule (exact id+version, must still be active, crop scope re-checked), the *current* latest decision-usable signal (quality-filtered) and the *current* readiness; a non-ELIGIBLE revalidation refuses the confirmation with the revalidation result, reasons, signal state and readiness in the error details.
- **Original provenance preserved**: the confirmed row carries the original rule id+version, time bounds and hard closures; it links back via `confirmed_from_assessment_id`; **the confirming user and time are recorded** (`confirmed_by_user_id`, `confirmed_at`, migration `p03_0007`) and returned resolved to the user ref. The source candidate is marked stale (`window_confirmed`) and versioned — preserved and traceable, not silently mutated, and not confirmable twice.
- **Manual user-defined boundaries remain available without conflating boundary confirmation with operational eligibility**: a user still defines custom bounds at evaluation time (`window_start`/`window_end` on `/windows/evaluate`) and then confirms that stored candidate; the confirmed window is execution-ready *only* because its current inputs were revalidated, and the response/UI text states that final plan approval stays with the P04 planning workflow.
- **Stale windows never appear execution-ready** in the API or UI: `_window_row` reports the *effective* value — the stored flag surfaced only while the row is neither stale nor time-expired (`expired` is computed at read time and returned). Regression: integration `test_stale_confirmed_window_never_execution_ready_at_read`, `test_expired_confirmed_window_never_execution_ready_at_read`.
- **Direct API negative tests plus a successful confirmation regression** (the review explicitly required more than UI restrictions): `TestReview01Task2Confirmation` — 10 tests covering the success flow (event `signal.window.confirmed` with confirmed window id, source assessment id, user ref, timestamp and `revalidated: true`), double confirmation, unknown id, wrong version, hypothetical rejection, hard-closure rejection, stale rejection, expired rejection and both effective-readiness gates.

### Task 3 — Unified readiness and signal change handling

- **One small shared function**: `signals/readiness.py` — `record_readiness_and_invalidate()` creates the `CropReadiness` row, invalidates the field's prior window assessments and emits the domain event. **Both existing readiness write paths now use it**: `POST /signals/readiness` (P03) and `POST /farm/fields/{id}/readiness` (P02, via a function-local import that keeps the farm→signals dependency explicit without an import cycle). Regression: `test_farm_readiness_path_shares_the_lifecycle`, `test_signals_readiness_path_emits_same_event_shape`.
- **Consistent transactional events**: both paths emit `farm.readiness.updated` with the same payload shape (field ref, status, observed_at, moisture, stale-window count, source endpoint).
- **Meaningful resource IDs and versions**: the event's `resource_ref` is the readiness record id (`read-…`) and `resource_version` is the observation's sequence number for the field — **never a version derived from the number of invalidated windows** (the pre-review code used `stale_count + 1`). Regressions assert the exact identity and its monotonic sequence.
- **Forecast refresh, public ingestion and rule changes invalidate affected assessments**: a successful refresh (inserted > 0) marks the org's non-hypothetical windows stale (`signals_updated`); public ingest does the same while the configured mode actually serves PUBLIC data; creating a **new version of an existing rule** marks that rule's windows stale (`rule_updated`, hypotheticals included because the rule itself changed). Hypothetical scenarios rest on manual assumptions and are untouched by signal refreshes. Regressions: `test_refresh_invalidates_signal_based_windows_only`, `test_public_ingest_invalidates_windows_in_public_mode`, `test_new_rule_version_invalidates_windows_of_that_rule`.
- **Time-based expiry reflected at read and confirmation**: `GET /windows` computes `expired` (slot end at or before now) and gates effective execution readiness; confirmation rejects past windows.
- **Historical results preserved**: stale marking keeps every row, its version increments and its provenance; nothing is deleted or relabeled.
- **Real-data events not unconditionally SYNTHETIC/disposable**: `emit_domain_event` gained explicit `origin`/`demo` parameters. Readiness events are `DERIVED`; a synthetic refresh is `SYNTHETIC`; **public-ingest events are `PUBLIC`/non-demo**. Regression: `test_ingest_event_is_public_not_synthetic`.
- **No new event bus or framework** — the same single `DomainEvent` envelope and helper; the P04 contract only gained honest labels and meaningful resource identity.

### Task 4 — Normalized public signal inputs and source state

The documented manual public-ingestion path is retained (no live ECCC connector, per the review):

- **Probability units and values validated before persistence**: `precip_probability` accepts only `fraction` [0,1] (stored as-is) or an explicit `percent` [0,100] (converted to `value/100` and relabeled `fraction` — the normalized store). Incompatible units (e.g. `mm`) and out-of-range values are structured 422s. Non-finite values are rejected by the schema (`allow_inf_nan=False`). Regressions: `test_percent_unit_converted_to_normalized_fraction`, `test_incompatible_precip_unit_rejected`, `test_fraction_out_of_range_rejected`, `test_percent_out_of_range_rejected`.
- **Invalid temporal relationships rejected**: issued ≤ valid_from < valid_to (pre-existing) plus the new `expires_at ≥ valid_to`; `expires_at` still defaults to `valid_to`.
- **Future-issued signals not usable as current evidence**: enforced at read/decision time (engine and API freshness) rather than rejected at ingest — a real forecast record legitimately carries future timestamps, but it is STALE until its issue time passes. Regression: `test_future_issued_signal_is_not_current_evidence` (ingested 2027-dated row shows STALE in `/current`).
- **Decisions require applicable coverage and appropriate quality**: decision paths (evaluation, confirmation revalidation) select the latest signal **filtered to quality OK/GOOD/CORRECTED**; SUSPECT/BAD rows remain visible with their labels but never feed eligibility. Ingest validates the quality vocabulary. Regression: `test_suspect_quality_excluded_from_decisions`, `test_unknown_quality_rejected`. Coverage stays org-scoped by construction (every query filters `org_id`).
- **Mode and retrieval state consistent across `/status`, `/current`, refresh and ingest**: the *configured* mode (`PRAIRIEOPS_SIGNALS_MODE`) is authoritative in both read endpoints; the persisted state row carries only the last retrieval attempt and cache. Ingest updates the cached last-valid signal for honest failure reporting but **does not mark retrieval as newly successful** (ingestion is not retrieval). Regression: `test_status_and_current_agree_on_the_configured_mode`.
- **Cached source provenance preserved during failures; no synthetic substitution for public data**: unchanged behavior, re-verified by the existing T02/T06 tests.
- **Manually ingested public data is not silently disposable in demo mode**: ingested rows are stored `origin=PUBLIC, demo=False` — real data. The demo reset's mixed-origin guard then **fails closed** on such rows instead of deleting them. Regression: `test_ingested_public_rows_are_not_demo_disposable`.

### Task 5 — Chronological evaluation gaps

The constant empirical-rate baseline is retained; `evaluation.py` now guarantees a sound partition:

- **Disjoint, strictly chronological splits**: `chronological_split` validates requested counts (non-negative, sum at most the valid dataset) and enforces `max(train event_time) < min(test event_time)` — **no equal-time record may straddle the boundary**, which is also exactly the "training labels were available at the holdout prediction cutoff" guarantee (a label materializes at its event time). Violations raise `InvalidSplit`.
- **run_baseline converts invalid partitions into an explicit INSUFFICIENT_DATA result** (`invalid_split: true` + reason) — never an unhandled 500. Regressions: `test_partition_exceeding_dataset_is_structured_not_500`, `test_equal_time_straddle_is_structured_not_500` (both assert 200 + structured status), unit `test_run_baseline_invalid_partition_is_structured_not_raised`.
- **Default splits never straddle either**: when counts are omitted, boundary-equal holdout records are absorbed into training until the split is strictly chronological (or the run honestly degrades to INSUFFICIENT_DATA). Regression: unit `test_default_split_absorbs_equal_time_boundary`.
- **Everything preserved**: rejected-record reasons, sample counts, coverage, **model identity** (`{"kind": "constant_empirical_rate", "version": 1}`), split boundaries (`train_from/train_until/holdout_from/holdout_until` + event-time lists + `disjoint: true`), and reproducible lineage for **both** datasets — the fixture keeps its sha256; inline records now carry a canonical `records_sha256`. Regressions: `test_inline_lineage_carries_records_hash_and_model`, unit `test_model_identity_and_split_bounds_persisted`, `test_train_labels_precede_holdout_strictly`.
- **The fixture still reproduces the specified numbers by computation**: train rate 0.5, holdout Brier 0.25, 4 train / 2 holdout — verified by the unchanged `test_fixture_run_computes_expected_numbers` and the acceptance T04 run in this iteration. No ML library added, no accuracy claims.

### Task 6 — State consistency and minimal interface corrections

- **PROGRESS.json repaired**: the duplicate P03 entry (a `NOT_STARTED` stub inside the phases array *and* a `READY_FOR_REVIEW` object appended after it) is replaced by one proper entry with the review-01 iteration record (the P01/P02 pattern); `active_phase` is now `P03`; the tested revision and evidence paths reference this iteration.
- **PROJECT_STATE.md corrected**: active phase, approved baseline (`main` at `ac21c38`, P02 merged at `b5b4351`) and review status now state P03 review-01 corrections applied, READY_FOR_REVIEW; a compact review-01 section documents the six fixes.
- **README.md status line corrected** from the stale "P01 — in review" to the actual P03 review state; the verification command reference updated to P03.
- **Weather/Crop interface updated** (`SignalsPanel.tsx`): confirmation now targets the stored assessment (sends `assessment_id` + `expected_state_version`, offered only for non-stale, non-expired, ELIGIBLE forecast candidates), the windows table shows expiry, the confirming user and time, and effective execution readiness; a new alert surfaces expired confirmed windows. The success notice states the boundary and current inputs were revalidated and that plan approval stays with P04.
- **Responsive behavior and component reuse preserved**: same card/table/badge system, no new components; the mobile 375px layout re-verified by the UI suite and a fresh mobile screenshot.
- **No P06 dashboard scope** was added.

## 2. Changes and engineering choices

| Path/module | What changed and why |
|---|---|
| `api/app/modules/signals/engine.py` | Rewritten gating (required-signal and readiness gates, full-slot coverage, future-issued, unified `>=` expiry boundary), final-slot clipping, `WindowError` + documented `MAX_SLOTS`, `RuleConfig.operation/crop_codes` + `signal_required()`/`applies_to()` |
| `api/app/modules/signals/evaluation.py` | `chronological_split` count validation + strict chronology with `InvalidSplit`; `run_baseline` returns structured INSUFFICIENT_DATA for invalid partitions; model identity and split bounds in every result |
| `api/app/modules/signals/readiness.py` (new) | The shared readiness lifecycle used by both P02 and P03 endpoints; `mark_field_windows_stale` / `mark_org_windows_stale` invalidation helpers |
| `api/app/modules/signals/router.py` | Rule-scope enforcement; window validation with structured 422; confirmation redesigned around assessment id + expected version + revalidation; readiness via the shared helper; refresh/ingest/rule invalidation; ingest normalization (units, temporal, quality, demo=False, PUBLIC-mode invalidation, cache-not-retrieval); configured-mode consistency in `/status`; effective execution readiness + expiry + confirmation traceability in `_window_row`; inline-records lineage hash |
| `api/app/modules/farm/router.py` | The P02 readiness endpoint delegates to the shared lifecycle (function-local import avoids the import cycle with signals/router, which reuses this module's helpers) |
| `api/app/modules/farm/events.py` | `emit_domain_event` gains explicit `origin`/`demo` parameters (defaults preserve existing callers; signals call sites pass honest labels) |
| `api/app/modules/signals/models.py` + `migrations/versions/p03_0007_review01_confirm.py` | Small forward migration adding `confirmed_by_user_id`, `confirmed_at`, `confirmed_from_assessment_id` (all nullable) to `work_window_assessments`; no existing column changes; upgrade path exercised by every integration test |
| `web/src/components/farm/SignalsPanel.tsx` | Confirm-by-assessment-id, expiry/stale/confirmation display, corrected copy |
| `scripts/screenshots_p03.py` | New `signals_confirmed_desktop.png` capture driving the full corrected confirmation flow through the real UI |
| `tests/unit/test_signals_engine.py`, `tests/integration/test_signals_api.py`, `tests/integration/test_system_endpoints.py` | 53 new regression tests (18 unit + 35 integration); one explicitly updated expectation (`/ready` revision `p03_0006` → `p03_0007`, caused by the new migration) |

Engineering choices worth noting:

- **Staleness before version drift in confirm rejections**: a stale row reports "stale — re-evaluate" (422) rather than "version drifted" (409), because staleness is the durable fact; a non-stale row with a drifted version still gets the 409 optimistic-concurrency answer.
- **Revalidation consumes the current signal but preserves the original rule and bounds**: the confirmed row records the signal that actually supports the decision, while `confirmed_from_assessment_id` keeps the full original provenance chain (the source assessment retains its signal reference, readiness snapshot and reasons).
- **Future-issued handling at usage, not ingestion**: real public forecast records legitimately carry future issue times; rejecting them at ingest would break the documented manual-ingest flow (and the existing T06 acceptance path). The guarantee the review asked for — never *usable as current evidence* — is enforced everywhere data is read or decided on.
- **Public ingest is not marked as retrieval**: the source-state row keeps its last retrieval attempt state while the cache points at the newest ingested row, so a failed live source still reads honestly (with cached, stale-labeled data) and an ingest never fabricates retrieval success.
- One pre-existing formatting drift in `tests/integration/test_farm_review02.py` (a blank line) was normalized by `ruff format` while preparing the commit; no semantic change.

## 3. Verification

Cumulative, at tested commit `c7e971a` (branch `p03-signals`):

- `python scripts/verify_phase.py P03` → **exit 0, 9/9 steps** (backend lint + format, web typecheck + lint + build, full test suite, acceptance-p01, acceptance-p02, acceptance-p03). Log: `docs/reports/assets_p03/verify_output_review01.txt`.
- Tests: **398 passed** (111 unit, 255 integration, 32 UI) — up from 345; the 53 additions are the review-01 regressions, and every prior suite is unchanged except the one documented `/ready` revision expectation.
- Acceptance: `bash scripts/acceptance_p03.sh` → exit 0, **P03 ACCEPTANCE: ALL CHECKS PASSED** (T01–T06 including the public/UNAVAILABLE mode servers). Log: `docs/reports/assets_p03/acceptance_output_review01.txt`; acceptance-p01 (35/35) and acceptance-p02 (72/72) re-ran green inside verify_phase.
- Fixtures: `signals_case.json` baseline still computes train rate 0.5, holdout Brier 0.25, 4 train / 2 holdout; the four window cases still pass verbatim.
- Screenshots (desktop 1280 / mobile 375): `docs/reports/assets_p03/` — `signals_weather_crop_desktop.png`, `signals_hypothetical_desktop.png`, **`signals_confirmed_desktop.png`** (new: full corrected confirmation flow — the capture script waits for `USER_CONFIRMED`, `confirmed by U_FARM_A_OWNER` and the `window_confirmed` stale marker before shooting, so the flow is asserted by construction), `signals_weather_crop_mobile.png`. All verified non-blank programmatically (size and non-white ratios printed in the run log).
- Offline throughout; no new dependencies; no force-push; `main` untouched at `ac21c38`.

## 4. Limitations and risk

- The evaluation remains the mechanics of a real pipeline on synthetic labeled data — not evidence of predictive validity for Saskatchewan conditions; the limitations text is persisted with every run.
- The PUBLIC mode still has no live connector (deliberate, per DATA_GOVERNANCE §1): ECCC MSC GeoMet stays the documented candidate and manual ingest the authorized offline path.
- Confirmation revalidation checks the inputs the engine consumes (signal, readiness, closures, rule); it cannot know about closures declared only in *other* evaluation requests — the review's "explicitly blocked period" (the assessment's own closure state) is covered.
- Refresh invalidates the org's signal-based assessments wholesale (any new forecast supersedes prior assessments); a finer per-field invalidation would need a signal-to-field coverage model that does not exist yet — documented as an honest coarse-grained invalidation.
- The unresolved Dependabot alert (#1, moderate) is untouched per the review's scope note; local `pip-audit`/`npm audit` remain clean and no vulnerability affecting this work was identified.
- Not blocked. Requesting re-review; no P04 code written, no merge performed.

## 5. State update

- PROGRESS.json: P03 single entry, READY_FOR_REVIEW, review-01 iteration recorded (corrective revision `c7e971a`), evidence paths for this iteration.
- PROJECT_STATE.md: P03 review-01 section; active phase, baseline and next-step lines corrected.
- MODULE_MAP.md: signals module row and migrations row updated (compact).
- Branch `p03-signals` pushed with the code commit `c7e971a` plus this docs commit; evidence published to the documentation repository under `Craft-PrairieOps-AI/P03/review-01/`.

**Owner/reviewer decision:** pending.
