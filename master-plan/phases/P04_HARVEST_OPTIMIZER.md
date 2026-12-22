# P04 — Harvest constraint planner
Prerequisite P03 APPROVED. Read specs/ENGINES.md §§2–3; specs/CONTRACTS.md; specs/QA.md; fixtures/planner_case.json.
## Implementation
1. Snapshot normalized task/resource/operator availability, windows, remaining work, constraints, assumptions and versions into immutable PlanSnapshot. Discretize UTC horizon, validate units, area, durations, compatible capability and rates; explicitly distinguish known/unmodeled travel, storage/haul constraints.
2. Implement deterministic greedy baseline and improvement optimization using a suitable solver/search, lexicographic maximize weighted acreage then documented soft cost/tardiness/tie-break. Enforce hard constraints listed in Engines §3 incl one machine/required operator, availability and hours, travel/setup if provided, storage/haul/yield if provided, no work duplication, closure/readiness. Record objective and solver status. Bound compute time.
3. Implement independent hard-constraint verifier (do not trust solver status), evaluate all assignments and remaining acreage; reject invalid returned schedule. Support no/partial/full feasible result and reasons. Record unknown/omitted constraints and readiness; unknown critical constraints prevent execution-ready claim but not labeled synthetic exploration.
4. Create generate/view plan API and farm timeline/assignment table; show task completion and unmet reasons, resource timeline, hard vs soft, data/source/config. On relevant signal/resource/disruption change mark plan outdated; fork candidate with typed changes and actual completed work excluded. 
5. Validate exact fixture, negative cases, randomized small instances using independent verifier. Keep solver optional only if equivalent actual improvement implementation; no fake schedule or hard-coded fixture response.
## Deliverables
Working optimizer + independent verifier, snapshot/result persistence, plan UI and actual regression suite.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P04-T01 | baseline planner_case (4 hours) | 160 ac fulfilled, 0 unmet; each slot ≤40 ac, no conflicts |
| P04-T02 | outage slots 1–2, no contractor | 80 completed (40 each F1/F2), 80 unmet; no work in outage |
| P04-T03 | add compatible contractor + operator slots 1–2 | 160 completed; no duplicate resource/operator/field assignment |
| P04-T04 | unready field, unavailable/no matching operator, negative rate, invalid windows | reject invalid input or feasible unmet; no unsafe assignments |
| P04-T05 | constrained travel/setup, max operator hours, haul/storage input | constructed overrun rejected by independent verifier; solver valid or partial |
| P04-T06 | deliberately corrupt candidate, timeout, repeated inputs, random small cases | verifier rejects; timeout honest status, feasible best or none; repeat deterministic; constraints hold |
| P04-T07 | record work then disruption replan | original snapshot unchanged, performed acreage not scheduled again |
## Stop
No cost claims/approval until P05; no real equipment control. Report actual solver limitations, objective/status, assignments and exact fixture outputs. Run earlier tests; stop.
