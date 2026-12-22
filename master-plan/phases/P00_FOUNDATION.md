# P00 — Foundation and walking skeleton
Prerequisite: initial owner launch. Read README, AGENTS, PROJECT_STATE, ROADMAP, specs/ARCHITECTURE.md, specs/QA.md and contracts §1.
## Implementation
1. Inspect repository; if code exists, record its baseline and reuse compatible modules. Choose one coherent stack (recommended architecture), record versions/rationale; scaffold web/API/database only, with no placeholder engine services. Pin dependencies and local setup commands. Add env.example without credentials; secret config from environment.
2. Create migrations, transaction/access patterns, health (process) and ready (DB/migration) endpoints. Establish isolated demo seeding from fixtures/seed_scenario.json and explicit reset confined to demo DB. Persistent storage must survive process restart. Demo persona selector is explicitly non-production until P01.
3. Create responsive shell and Farm/Industry/Regional navigation, empty-state explanation for not-yet-built features, shared error/loading components, API health status and demo badge. Do not present fake metrics or dead action buttons.
4. Add unit, API integration and UI smoke infrastructure, formatter/lint/type checks, no-network standard tests and CI runnable locally. Provide documented `python scripts/verify_phase.py P00` or one equivalent phase-aware command, nonzero on failure. Add sample smoke test. 
5. Create MODULE_MAP.md with actual paths, key module responsibility, public entry point, tests and dependencies. Update PROJECT_STATE/PROGRESS per AGENTS. Include install, migrate, seed, run, verify and reset commands in implementation README (preserve master plan docs). 
## Deliverables
Bootable real skeleton, migrations, sample persisted record, seed scripts, phase verification wrapper, repo navigation and runbook.
## Acceptance
| ID | Reproducible check | Pass |
|---|---|---|
| P00-T01 | Fresh clone/config, install, migrate, seed, start | web/API/DB come up using documented commands; health and ready return success |
| P00-T02 | Stop DB, query ready; restore DB | not-ready then ready; no false green |
| P00-T03 | Read seeded record; restart app and DB | same durable record; rerun seed does not duplicate |
| P00-T04 | visit all three routes at desktop/mobile widths | coherent shell, synthetic badge; unavailable features accurately labeled |
| P00-T05 | run verification, temporarily introduce controlled failing test then restore | nonzero on failure; final pass; record commands and counts |
| P00-T06 | inspect env and demo reset safeguards | no real secrets; reset refused outside demo |
## Stop
No real authentication, engine calculations or external connectors in this phase. Report actual setup/versions, test output, screenshot and remaining assumptions using templates/PHASE_REPORT.md. Stop at READY_FOR_REVIEW or BLOCKED.
