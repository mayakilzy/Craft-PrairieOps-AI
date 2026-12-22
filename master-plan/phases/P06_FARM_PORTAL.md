# P06 — Complete farm experience and intermittent connectivity
Prerequisite P05 APPROVED. Read specs/UX.md; specs/PRODUCT.md farm; specs/CONTRACTS.md; QA.
## Implementation
1. Combine existing modules in Farm Manager workflow: choose season -> map/assets/readiness -> signals -> generate plan -> disruptions and alternatives -> economics -> approve -> decision/history/outcomes. Do not duplicate engine logic in UI. Dashboard cards derive from real API, drill down into underlying records; distinguish unknown and modeled. 
2. Add operator view restricted to assigned approved work and observation entry. No operator approval, private economics or unrelated farm records. Filter on server. Handle outdated plan and state transitions explicitly.
3. Implement limited offline cache of authorized demo/own necessary records with freshness marker and safe local queue for eligible observation drafts/submissions (not approvals, offers, consent or privileged mutations). Queue stable idempotency key, timestamps and version; retry on reconnect. On expired session require login and reauthorization; deny/resolve version conflict visibly. Clear scoped cache on logout/org switch as appropriate.
4. Responsive UI for desktop, mobile/tablet, keyboard and accessible labels. Implement coherent empty/loading/error/partial/stale states, onboarding and seeded demo replay guidance. Ensure every surfaced button works or clearly disabled with reason.
## Deliverables
Complete usable Farm portal, operator workspace, offline behavior and end-to-end tests for milestone A.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P06-T01 | fresh seeded user follows complete farm workflow | creates actual plan, disruption candidate, comparison/approval, observation; persistence/reload correct |
| P06-T02 | operator role attempts approval/financial data/direct API | denied; assigned work and appropriate entry allowed |
| P06-T03 | disconnect, draft observation, reconnect twice | clear offline status; observation saved exactly once; no offline approvals |
| P06-T04 | reconnect after access revoked or version conflict | safe reauth/visible conflict; no unauthorized write or overwrite |
| P06-T05 | mobile, keyboard, empty/error, all exposed actions | readable/functional without fake buttons; test meaningful actions |
| P06-T06 | regress planner and economics fixtures through UI/API | expected numerics and synthetic/observed labels remain accurate |
## Stop
No production pilot claim. Run earlier regression; record full end-to-end journey and constraints. Milestone A ready only if acceptance passes. Report and stop.
