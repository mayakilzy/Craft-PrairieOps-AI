# Craft PrairieOps AI — Master Plan v1.0

**AgentCraft AgTech & Robotics | Engineering handoff for GLM**  
**Status:** product design and implementation roadmap, approved scope proposed for staged construction; not a claim of a finished or field-validated product.  
**Market focus:** Saskatchewan, Canadian Prairie grain/oilseed/pulse farms, equipment/service businesses, and regional research/administrative users.

## Start here (mandatory, small reading set)

1. Read [AGENTS.md](AGENTS.md) and [PROJECT_STATE.md](PROJECT_STATE.md).
2. Read [ROADMAP.md](ROADMAP.md). Identify the one active phase and its dependencies.
3. Read only that phase file plus the specific specification sections it references. Do NOT load every phase or the whole repository into context.
4. Implement the active phase, run its explicit acceptance tests and the accumulated fast regression suite, update compact project state, and submit a phase report using [templates/PHASE_REPORT.md](templates/PHASE_REPORT.md).
5. Stop at the phase gate. The owner/reviewer must approve the report before work on the next phase starts. A failing test is not an approval. Do not silently bypass a gate.

The roadmap intentionally builds a **real, end-to-end, three-portal product slice** with a working harvest resilience core. Industrial, regional, AI and robotics components must be real within the stated demo scope; production data, agronomic calibration, external connections and actual machine control are separately gated.

## Repository map

| File | Purpose |
|---|---|
| AGENTS.md | Small standing implementation instructions; only crucial guardrails |
| PROJECT_STATE.md, PROGRESS.json | Compact live handoff; update after each phase |
| ROADMAP.md | Ordered sequence and dependencies |
| specs/PRODUCT.md | Product vision, scope, roles, feature IDs and workflows |
| specs/ARCHITECTURE.md | Lean architecture, module boundaries and evolution |
| specs/CONTRACTS.md | Domain models, event/API and permission contracts |
| specs/ENGINES.md | Algorithmic behavior, mathematical models and fixtures |
| specs/UX.md | Three portals and interaction behavior |
| specs/DATA_GOVERNANCE.md | Data provenance, permissions, privacy, adapter strategy, robotics safety |
| specs/QA.md | Cross-phase testing, evidence, release and pilot prerequisites |
| phases/ | One detailed implementation task per phase, P00–P14 |
| fixtures/ | Small, deterministic reference datasets and expected outcomes |
| templates/ | Phase reports, lightweight decision note, pilot evidence template |
| OWNER_GUIDE_AR.md | Arabic owner instructions |
| GLM_LAUNCH_PROMPT.md | Copy/paste first instruction to GLM |

## Operational non-negotiables vs engineering freedom

Correctness, tenant isolation, explicit consent, testable calculations, provenance, meaningful errors, human approval, non-actuating robotics, reproducible tests, and phase reporting are essential. Technology choices and internals should remain flexible: use the recommended stack as a low-complexity baseline; modify it when there is a reason and record the decision briefly. Do not create a vast compliance framework, dozens of abstractions or decorative services merely to follow architecture terminology.

**Implementation, not paperwork, is the objective.** This repository is the specification package; it does not contain the future application itself. No outside accounts, credentials, proprietary machine interfaces or paid data are assumed. Do not imitate an incumbent's UI. Implement an original product with verifiable simulated/public data.

## Product acceptance statement

The result should enable a credible interactive demonstration in which a farm manager plans harvest, detects or enters a disruption, compares feasible alternatives with financial assumptions, optionally requests a service, accepts a provider response, replans, and sees consented, sufficiently aggregated metrics in a regional view. It should also expose a safe educational telemetry simulator. All three portals must be usable independently, and their integration must be demonstrated end to end.

Clinical, agronomic, operational, monetary and predictive claims must stay inside the data and model evidence available. Field readiness, live external integrations, research collaboration, funding eligibility, and operating/immigration authorization must never be represented as already secured.
