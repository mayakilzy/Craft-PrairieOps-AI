# P08 — Industrial capacity, triage and equipment intelligence
Prerequisite P07 APPROVED. Read specs/PRODUCT.md industry; specs/ENGINES.md §§3–5; specs/CONTRACTS.md; specs/UX.md; fixtures/industrial_case.json.
## Implementation
1. Implement provider own resource/capacity calendar and service jobs with capabilities, duration estimates, slots and status. Show utilization per time bucket, remaining capacity and unknown estimates. Provider cannot see farm data beyond grant.
2. Implement queue triage with explicitly configured priority factors (urgency, due window, shared estimated impact, eligibility, capacity). Rank eligible requests with traceable factors/stable tie; no priority from protected personal data. Respect unavailable staff, no conflicts, contractual/safety exclusions. Authorized dispatcher approves or changes ranking/assignment with reason; no actual dispatch. 
3. Compute observed service response interval (request→first response), service duration (observed start→end) and counts with coverage; estimates separate. Missing timestamps excluded with count, not zero. Own provider data only.
4. Manufacturer lab: add equipment profiles (rate/capabilities/cost assumptions), representative workload, compare using shared planner/simulator/economics. Show coverage, hours, costs and explicit assumptions, no unverified OEM/maintenance reliability claims. Export reproducible comparison.
5. Implement a generic read-only machinery/service status import adapter (documented CSV/JSON schema, scoped asset mapping, units, timestamp, source, validation and dedupe). Support simulated and authorized manual imports; display raw status/quality without unverified failure diagnosis. No manufacturer API credentials required.
## Deliverables
Provider capacity board, real triage/scheduling, metrics and comparative equipment lab.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P08-T01 | industrial_case capacity/assign conflicting jobs | at most available capacity; ineligible job unassigned; reasons |
| P08-T02 | triage same eligible inputs twice and manually override | stable ranked factors; only authorized override with reason |
| P08-T03 | response/duration fixture | 2 h response; 3 h service duration; missing record excluded and coverage shown |
| P08-T04 | compare 40 vs 60 ac/h, 3 slots, 180 ac workload | A 120 ac/60 unmet; B 180/0; costs by supplied rates; modeled label |
| P08-T05 | IND_B queries A calendar/metrics or nonshared raw requests | deny/no leaks |
| P08-T06 | import valid status event, duplicate, invalid schema, wrong owner | valid once; invalid/wrong owner denied; no automatic diagnosis or command |
## Stop
No actual dispatch, certified maintenance predictions, sensor-failure claim or external marketplace. Run earlier tests; report comparative numbers and constraints; stop.
