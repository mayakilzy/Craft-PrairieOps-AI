# P03 approval record — Signals and prediction

**Decision:** APPROVED / MERGED
**Approved by:** Ayman (owner) on ChatGPT's independent conditional review, 2026-12-24
**Phase branch:** `p03-signals` (tested head `7c262c8`, branch history preserved)
**Merge commit:** `0979753` (`main`, merge — no fast-forward, no force-push)
**References:**
- Tested review-02 implementation: `ae8845d` — https://github.com/mayakilzy/Craft-PrairieOps-AI/commit/ae8845d
- Pre-merge maintenance: `7c262c8` — https://github.com/mayakilzy/Craft-PrairieOps-AI/commit/7c262c8
- Merge: `0979753` — https://github.com/mayakilzy/Craft-PrairieOps-AI/commit/0979753

## Approval trail

1. **Initial implementation** (`839a8c8`) → ChatGPT review-01: CHANGES_REQUIRED (six tasks) → corrected at `c7e971a` (review-01 report: `docs/reports/P03_REVIEW-01_2026-12-24.md`).
2. **Review-01 publication** (`38b4fc0`, tested `c7e971a`) → ChatGPT review-02: FINAL_CORRECTIONS_REQUIRED (four tasks) → corrected at `ae8845d`, docs at `c90992e` (report: `docs/reports/P03_REVIEW-02_2026-12-24.md`).
3. **Review-02 review** — ChatGPT accepted all four corrective tasks (423 tests, 9/9 verify steps confirmed) and issued **CONDITIONAL APPROVAL**: two small pre-merge maintenance cases, no separate review cycle if the maintenance checks and cumulative verification pass.
4. **Pre-merge maintenance** (`7c262c8`) — both cases implemented with regressions; `python scripts/verify_phase.py P03` → exit 0, 9/9 steps, **431 tests passed** (log: `docs/reports/assets_p03/verify_output_maintenance.txt`).
5. **Merge** — `p03-signals` merged into `main` with `--no-ff` (`0979753`); cumulative verification re-run on the merged baseline → exit 0, 9/9 steps, **431 tests** (log: `docs/reports/assets_p03/verify_output_merged.txt`).
6. **Publication** — approval evidence under `Craft-PrairieOps-AI/P03/approval/` in the docs repository; live state, HANDOFF_PROMPT.md and mirrors updated.

## Pre-merge maintenance (the two conditional cases)

1. **Historical rule versions.** Databases created by earlier P03 revisions may already contain multiple active versions of the same rule id. The authoritative current version is defined as the highest active version; only it can grant operational eligibility or confirmation — evaluation with an explicit older-but-still-active version is a structured 422 `rule_not_active`, and confirmation of a candidate produced under such a version is a 422 naming the authoritative version. Historical rows stay readable, organization isolation is unchanged, and creating a new version through the API re-establishes the single-active invariant. Regression constructs the legacy multi-active state by inserting a second active version directly (the pre-review-02 database shape) and verifies both rejection paths plus the restoration.
2. **Unresolved signal provenance.** `signals/eligibility.py` now distinguishes a genuinely signal-independent readiness-only window (`signal_id` NULL → mode-independent) from a signal-dependent row whose referenced signal origin could not be resolved (fails closed with reason `signal_origin_unresolved`, never treated as signal independence). The confirmed row records the actual revalidated signal basis — the covering signal used at confirmation time, or genuinely signal-less for readiness-only rules — instead of inheriting the original candidate's reference, so the confirmation response and later window listings agree by construction. Regressions cover the unit matrix, the readiness-only agreement across response/listing/other modes, and the deleted-signal fail-closed listing behavior.

## Verification summary

| Check | Result |
|---|---|
| `python scripts/verify_phase.py P03` at `7c262c8` (maintenance commit) | exit 0, 9/9 steps, 431 tests |
| `python scripts/verify_phase.py P03` at merged `main` (`0979753`) | exit 0, 9/9 steps, 431 tests |
| `bash scripts/acceptance_p01.sh` | 35/35 PASS |
| `bash scripts/acceptance_p02.sh` | 72/72 PASS |
| `bash scripts/acceptance_p03.sh` (T01–T06) | ALL CHECKS PASSED |
| Test totals at merge | 129 unit + 266 integration + 32 UI = 431 |
| Schema | unchanged by the maintenance (no new migration; p03_0007 remains the head) |

## Honest limits carried forward

- No live public weather connector (ECCC MSC GeoMet remains the documented candidate; manual ingest is the authorized offline path).
- The evaluation pipeline demonstrates mechanics on synthetic labels, not agronomic validity.
- Refresh invalidation is org-wide; per-field invalidation remains future work.
- Dependabot alert #1 (moderate) is tracked as a separate maintenance follow-up.

## Next

P04 — Harvest Constraint Planner on `p04-harvest-optimizer` from the approved main baseline (`0979753`). The planner consumes `api.app.modules.signals.eligibility.effective_window_eligibility` as its window-readiness contract.
