# P01 — Identity, tenant boundaries, consent and audit
Prerequisite P00 APPROVED. Read specs/CONTRACTS.md §§1–3, 5–6; specs/DATA_GOVERNANCE.md; specs/ARCHITECTURE.md.
## Implementation
1. Implement Organization, User/Membership and role policies from contracts/data governance. Choose established session/auth mechanism with secure password handling or configured identity provider, expiration and logout. Demo personas must be isolated and disabled by default outside demo. Seed synthetic farm A/B, industrial A/B, regional organizations and scoped users.
2. Enforce active membership and authorization server-side before queries/mutations, including direct object access, exports and event handlers. Org switch requires membership. Never trust client org/role claims. No implicit universal read for administrators.
3. Implement consent create/list/revoke, explicit recipient or purpose, fields/scope, effective time, expiration, state version; default deny. Separate regional aggregation and training. Record decisions and redacted audit events; include correlation and UTC time. Explicit policy for expired/revoked share and cache invalidation. Enforce at access time, not UI only.
4. Implement org/role-aware navigation, permission-denied and session-expired states, consent panel with grant status and targeted scope. Audit viewer scoped to authorized events. Save only minimally required details.
5. Implement authorized team management (add/disable existing synthetic members, assign allowed org roles, no self-promotion; no real email/invitations). Expose owner-scoped export/deletion request recording with clear pending state, not false erasure. Add version conflict and atomic event handling, idempotency test harness; update module map and contract docs for actual API.
## Deliverables
Real scoped auth/access, consent persistence and lifecycle, audited mutations and UI.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P01-T01 | login as each seed persona, switch org without membership, logout | valid access only; unauthorized switch and old session denied |
| P01-T02 | farm A accesses farm B IDs/list/export (direct API), provider and regional ask for raw farm twin | deny/no private records; no ID leak through error |
| P01-T03 | grant FARM_A to IND_A for request scope; try IND_B and ungranted field | only exact target/scope allowed; training and region still denied |
| P01-T04 | advance injected clock past expiry; revoke fresh grant | immediate deny; old cached/shared view invalidated |
| P01-T05 | stale consent version, role self-promotion, nonmember mutation | conflict or denied; state unchanged |
| P01-T06 | audit mutation and reject event retry; demo auth route in non-demo | audit minimally identifies action; duplicates idempotent; demo access disabled |
## Stop
No personal data import or blanket grants; no real identity provider required for demo. Evidence include actual persisted rows from isolated test DB, redacted audit and deny results. Run P00 regression; report and stop.
