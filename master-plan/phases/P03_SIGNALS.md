# P03 — Climate and crop signals, readiness and prediction
Prerequisite P02 APPROVED. Read specs/ENGINES.md §2; specs/CONTRACTS.md; specs/UX.md; specs/DATA_GOVERNANCE.md.
## Implementation
1. Implement normalized WeatherSignal adapters (synthetic fixture, optional documented public adapter, unavailable), injected clock, issued/valid/expires timestamps, units, observed vs forecast, coverage, provenance and retrieval state. Public connector uses explicit switch/credentials if required; no silent mode fallback. Cache last valid data with stale warning. Use fixtures/signals_case.json for semantic checks.
2. Add authorized observation/readiness confirmation and configured versioned operation rules; implement slot window evaluator ELIGIBLE/INELIGIBLE/UNKNOWN with reason/source. Hard closure wins; stale/missing input cannot grant work. Forecast window is a candidate, not approval. Separate user-confirmed windows from forecast and hypothetical override; hypothetical remains not execution-ready.
3. Display forecast/observation timeline, freshness and source, readiness, reason-bearing work windows and actionable alerts; allow explicit manual input with provenance rather than blocking all hypothetical work. Record disruption/change events and contract for later replan.
4. Build transparent predictive evaluation pipeline: validate labels/features/issued timestamps, chronological train/holdout, predict baseline probabilities without future leakage, calculate Brier, sample size/coverage, persist version and lineage. Run exact toy fixture; insufficient samples -> INSUFFICIENT_DATA. Optional richer model must beat/compare baseline on holdout, not a demo claim of accuracy.
## Deliverables
Real signal/window evaluator, data adapter and freshness UI, readiness workflow, reproducible evaluation results.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P03-T01 | fresh + confirmed ready + allowed rule; hard closure | first eligible candidate and second ineligible with reasons |
| P03-T02 | stale/missing weather, unknown readiness, source fails | affected slots UNKNOWN or blocked; time/source retained; public never silently synthetic |
| P03-T03 | manual hypothetical scenario when missing signals | scenario allowed with explicit assumption, not execution-ready |
| P03-T04 | signals_case fixture probability baseline on chronological split | train rate 0.5, holdout Brier 0.25, 4 train/2 test, no future data; synthetic label |
| P03-T05 | change readiness then inspect previous window/version | change event + stale marker; prior result traceable |
| P03-T06 | public adapter disabled, farm B requests A observations | useful demo/offline and authorized access only |
## Stop
No validated SK agronomic model, disease diagnosis or chemical advice. No automatic approval. Run earlier tests, note actual model/data limitations; report and stop.
