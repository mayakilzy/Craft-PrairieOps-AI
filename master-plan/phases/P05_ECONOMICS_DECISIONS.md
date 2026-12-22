# P05 — Scenario simulator, economics and decision memory
Prerequisite P04 APPROVED. Read specs/ENGINES.md §§4–5; specs/CONTRACTS.md decision lifecycle; specs/UX.md; fixtures/economics_case.json.
## Implementation
1. Persist immutable scenario branches referencing plan snapshot, typed assumptions/changes, scope and provenance. Allow alternative availability, contractor, windows/costs/risks; deterministic planner run per branch. Validate probability scenario set sums to 1, not arbitrary independent combinations. No mutation of actual/approved data.
2. Implement Decimal/cents CAD cost comparator; compute expected loss from explicit exposure/probability/loss-per-acre, add incremental service/operating costs, show omitted categories and no double count. Support sensitivity and break-even with zero denominator -> not applicable. Use economics fixture independently of planner fixture; actual exposure only if supplied/derivation documented.
3. Build scenario compare with fulfilled/unmet acreage, risk/cost breakdown, assumptions, potential advantage (not observed savings), sensitivity chart/table and export. Save/rename/discard. Show why chosen option beats alternative and uncertainty.
4. Implement plan approval by authorized farm manager, current exact candidate version, hard verifier/current data; partial only with explicit unmet acknowledgment, unknown hard constraints block execution-ready approval. Retain old versions, reasons and superseded/withdrawn states; create DecisionRecord. Demo approves only synthetic assumptions explicitly.
5. Record actual observations and outcomes independently: completed area, hours, cost and evidence; validate aggregate limits and provenance. Show modeled vs observed side by side, not causal savings. Emit scoped plan/outcome events; replan remains candidate.
## Deliverables
Actual economic/scenario engine, comparator UI, versioned approval and decision/outcome ledger.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P05-T01 | baseline/alternative economics_case p=.4 | CAD 6400 vs 5100; modeled advantage 1300 |
| P05-T02 | p=.1 and p=0, break-even | 1600 vs 3900 (−2300), 0 vs 3500; break-even 0.2916667 within tolerance |
| P05-T03 | negative cost, invalid p, probabilities not summing to 1, zero exposure difference | rejected except valid zero difference -> no break-even |
| P05-T04 | branch baseline, compare, delete hypothetical | baseline immutable; no live record changed |
| P05-T05 | approve exact feasible candidate; stale/unauthorized/infeasible approval; partial w/o acknowledgment | exact authorized approval only, invalid cases fail |
| P05-T06 | add actual 40 ac with provenance, replan | ledger preserves planned vs actual; no double-count, no auto approval |
## Stop
No field-validated financial outcomes. Run cumulative tests; report arithmetic inputs/outputs, approval/audit evidence, scenario screenshots and limitations; stop.
