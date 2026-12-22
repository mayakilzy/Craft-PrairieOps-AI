# P13 — Integrated vertical demo and hardening
Prerequisite P12 APPROVED. Read all specs via module map; specs/QA.md and all fixtures.
## Implementation
1. Create a reproducible guided demo with reset/seed isolated: Farm A harvest plan -> outage -> partial result -> economic option -> scoped request -> provider triage/offer -> exact acceptance -> candidate replan -> human approval -> observed outcome sample -> regional aggregates/suppression using other consenting synthetic farms. This is a single actual data path, no separate hard-coded dashboards. Distinguish economics fixture vs planner acreage and observed vs modeled. 
2. Show regional public baseline and what-if, manufacturer comparison, copilot explanations/citations and robotics simulator. Build demo guide and navigation; keep all 3 levels functional, incl role-specific sessions. Audit actual shared events and denial. 
3. Exercise clean boot, resize/accessibility (label/focus, keyboard, contrast, charts/tables), errors/empty/stale/offline, all actionable controls; repair broken links and dead buttons. No placeholder data presented as real. Do not invent new features/styles at this stage.
4. Run full actual unit/API integration/UI suite. Benchmark synthetic 100 fields, 20 machines, 72h horizon on documented local hardware: target ≤10s for candidate; bounded timeout and verified feasible fallback if exceeded, record actual memory/runtime/optimality status. Profile only measured issues; avoid premature distributed architecture.
5. Security and data audit: tenant/path/API isolation, consent revoke and caches, no secrets, prompt injection, no unauthorized adapter/actuation, error/log redaction, dependency scan where available and note limitations. Fix high-impact issues before acceptance; report unresolved issues honestly.
## Deliverables
Runnable coherent demo, scripted/tested end-to-end journey, benchmark and security/usability evidence.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P13-T01 | clean demo workflow from plan to regional effect across accounts | every step actual persistence/events; planner 160→80→160; authorized approval only |
| P13-T02 | compare economics and manufacturer fixtures; regional consent join/revoke | expected values, suppression, no IDs; output origin clear |
| P13-T03 | copilot and robotics end-to-end with no network/LLM key | usable verified results/citations + safe simulation |
| P13-T04 | cumulative suite, cross-role misuse, duplicate events, stale/expired/unknown | passes; no high-impact integrity/privacy flaws |
| P13-T05 | actual UI actions and responsive/keyboard paths, offline reconnect | no dead active controls; meaningful actions tested |
| P13-T06 | documented benchmark scenario with timeout | target or bounded verified fallback; measured performance and trade-offs documented |
## Stop
No live pilot claim; milestone C candidate only. Save demo walkthrough and representative screenshots/test log refs, report and await approval.
