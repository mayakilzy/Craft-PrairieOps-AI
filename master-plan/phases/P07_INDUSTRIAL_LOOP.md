# P07 — Industrial service coordination
Prerequisite P06 APPROVED. Read specs/PRODUCT.md industrial; specs/CONTRACTS.md §§2–5; specs/DATA_GOVERNANCE.md; specs/UX.md; fixtures/planner_case.json.
## Implementation
1. Add industrial org profile/catalog (manufacturer/dealer/service branches/capability/region) with own editor. Implement scoped ServiceRequest draft/send to chosen provider and granular active consent; share only selected asset label/type, need, time and user-approved impact summary, not twin or private field/cost data.
2. Provider inbox and offer editor for request-specific availability, costs CAD, assumptions, expiry and version. Implement finite state machine, update/withdraw and explicit owner accept or decline of exact valid quote. Reject stale, wrong target, expired or revoked actions. Add audit and event dedupe.
3. On authorized acceptance/status change create typed availability/service assumption with source, expiration and version; planning module marks outdated and user can generate new candidate. No approval/reservation/payment/dispatch. If consent revoked, pending shared view blocked; retain farm-owned history and minimal audit. Expired offer not a valid plan resource.
4. Build farm request/offer comparison and provider inbox/status flows with explicit demo labels, response/estimated-vs-actual time and explanations. Show plan changes/estimated advantage using existing engines, not duplicate math.
## Deliverables
Working cross-role request/offer coordination and replan integration.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P07-T01 | FARM_A grants IND_A scope and sends request, IND_A offers version 1, farm accepts | authorized loop persists; provider sees only allowed data |
| P07-T02 | IND_B direct ID/list, farm B access, revoked/expired grant | deny; shared view invalidated; audit redacted |
| P07-T03 | change offer v1→v2, attempt accept v1/expired v2 | reject; no availability or acceptance event |
| P07-T04 | accept valid contractor/O2 availability in planner_case outage | replan candidate 160 ac versus 80; previous approved state unchanged |
| P07-T05 | resend idempotency key, event retry, invalid status transition | no duplicate request/resource/offer; invalid transition denied |
| P07-T06 | updated/expired availability after accept | plan marked stale, candidate regenerated without invalid availability; no booking |
## Stop
Internal simulated coordination, no commercial commitment/live dealer API. Test authorization through actual API/persistence and earlier fixtures; report and stop.
