# P10 — Consent-gated regional aggregates and impact scenarios
Prerequisite P09 APPROVED. Read specs/ENGINES.md §§4–5; specs/DATA_GOVERNANCE.md; specs/CONTRACTS.md; fixtures/regional_case.json.
## Implementation
1. Define small catalog of metrics, fixed region/period buckets, units, eligibility and denominator (e.g. eligible modeled/observed completed/exposed acreage, provider capacity where authorized). Keep modeled and observed separate; provenance and coverage required. Do not expose individually identifying inputs/precise locations.
2. Produce vetted contributions inside owning module from explicitly active consent for regional purpose. Use distinct organization IDs internally and event/metric/period idempotency; recompute after revoke/expiry. Restrict supported queries to fixed buckets/catalog; avoid drill-down/differencing and unsafe overlapping releases. 
3. Enforce default k=5 distinct farms and dominance >40% for additive metrics (document zero/negative policy and suppress where necessary), suppress unsafe counts, fields and values; no raw IDs in API/exports. Do not defeat privacy through totals/subtractions or cache. Explain suppression and limits; not a guarantee of anonymous public release.
4. Implement regional what-if engine from aggregate eligible or separately synthetic representative inputs: changes in capacity, hours/window and selected explicit costs; show included scope, modeled result and sensitivity/coverage; no automatic extrapolation, claims of causal savings or observed environmental benefit.
5. Region portal map and metrics, suppression badges, consent coverage, scenario compare/export; service status updates trigger only appropriate aggregation, not raw access. 
6. Add separate resource-pressure and economic/sustainability views: opted-in distinct disrupted farms, unique affected acreage, service wait with denominator and unit; observed versus modeled cost, measured fuel only with source and consent. CO2 not calculated absent explicit factor, unit, method and baseline. Apply suppression for each metric and origin.
## Deliverables
Privacy-safe regional aggregate APIs/UI and regional simulation with traceable inputs.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P10-T01 | regional_case 5 participants ×100 | 500 ac, distinct 5, synthetic label; no IDs or precise shapes |
| P10-T02 | 4 participants or one >40% | suppressed; no precise count/value through export/API/cache; boundary 40% handled per rule |
| P10-T03 | duplicate event then revoke one consent | no double-count; recompute suppresses, stale aggregate not served |
| P10-T04 | unsupported filter, drill-down, overlapping total query that permits differencing | deny or safe suppression; no reconstructable small cell |
| P10-T05 | what-if representative 3 equivalent machines ×40 ac/h ×2h vs 4 machines | modeled capacity 240 vs 320 ac, not actual observed savings; exact assumptions |
| P10-T06 | authorized own farm details vs region access | farm views its own; regional role cannot read individual ledger/consents |
| P10-T07 | input observed and modeled costs, incomplete fuel inputs | separate protected cells, correct coverage, no invented CO2 or savings |
## Stop
No province-wide extrapolation; field privacy/official policy review separate from demo. Run integrated governance and earlier tests; report and stop at milestone B.
