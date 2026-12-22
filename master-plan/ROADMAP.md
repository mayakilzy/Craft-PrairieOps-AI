# Sequential implementation roadmap — v1.0

The sequence is intentional. P00–P06 create useful farm intelligence; P07–P08 add the industrial coordination loop; P09–P10 add regional intelligence; P11 adds explainable copilot and knowledge; P12 adds safe robotics integration; P13 integrates and verifies the demo; P14 prepares a controlled pilot/release. Each phase has a defined scope, deliverables, tests, and approval gate. No phase skips dependencies. Tests and contracts from earlier phases remain active unless explicitly revised and retested.

| Phase | Mission | Output / exit gate | Primary feature IDs |
|---|---|---|---|
| [P00](phases/P00_FOUNDATION.md) | Walking skeleton and context system | Run web+API+DB; health, migration, seed, regression command; repo map | FND-01–04 |
| [P01](phases/P01_GOVERNANCE.md) | Identity, tenant scope, consent and audit | Proven cross-tenant deny; roles, demo separation, consent lifecycle | GOV-01–05 |
| [P02](phases/P02_FARM_TWIN.md) | Farm digital twin, field map, imports | Validated real domain data and geometry; farm profile and resource CRUD | FARM-01–04, GEO-01 |
| [P03](phases/P03_SIGNALS.md) | Climate/crop signals, data freshness, rules | Explicit public/synthetic adapters, confirmed readiness, alerts, scenario inputs | FARM-05–06, PRED-01–02, DATA-01 |
| [P04](phases/P04_HARVEST_OPTIMIZER.md) | Harvest constraint planner | Actual feasible schedules from input; handles outage and no/full/partial solutions | AI-OPT-01–03 |
| [P05](phases/P05_ECONOMICS_DECISIONS.md) | Economics, risk scenarios and decision memory | Comparable expected cost, sensitivity, approved plans, actual vs modeled ledger | AI-SIM-01–03, AI-ECO-01–03, FARM-07–08 |
| [P06](phases/P06_FARM_PORTAL.md) | Complete farm portal and offline core | Usable end-to-end farm manager flow, responsive, safe offline behavior | FARM-09–11 |
| [P07](phases/P07_INDUSTRIAL_LOOP.md) | Industrial service coordination | Request/offer/accept/status, consented scoped sharing, time changes trigger replan | IND-01–05, INT-01, FARM-12 |
| [P08](phases/P08_INDUSTRIAL_INTELLIGENCE.md) | Industrial capacity and manufacturing intelligence | Own capacity, triage, service metrics and simulation-based equipment analysis | IND-06–09 |
| [P09](phases/P09_REGIONAL_BASELINE.md) | Regional public baseline | Six-region or configured-region view, public datasets and coverage/freshness | REG-01–04 |
| [P10](phases/P10_REGIONAL_IMPACT.md) | Regional privacy aggregation, scenarios and impact | Consent-gated aggregates, suppression, transparent regional simulation | REG-05–08 |
| [P11](phases/P11_COPILOT.md) | Copilot, RAG, explainability and bounded agents | Typed tools, source/version-aware answers, no fabricated results; fallback | AI-RAG-01–03, AI-EXP-01–03, AI-AGT-01 |
| [P12](phases/P12_ROBOTICS_LAB.md) | IoT/Robotics Lab | Safe simulated telemetry, mission sandbox, authorized device adapters | ROB-01–05 |
| [P13](phases/P13_INTEGRATED_DEMO.md) | Integrated vertical demo and hardening | Three portals + robotics, real data flow, end-to-end tests, performance/usability | DEMO-01–04 |
| [P14](phases/P14_RELEASE.md) | Release, operability and controlled pilot | Deployable demo, restore, security evidence, pilot guidance; honest limitations | REL-01–05 |

## Phase gates

- Each phase: deliver implementation, evidence and phase report; do not proceed without approval.
- Core milestone A (P06): one farm can run an authentic harvest resilience workflow from real inputs on synthetic/public demo records.
- Integrated milestone B (P10): farm-provider-regional data loop works with consent; regional data is honestly bounded.
- Product milestone C (P13): demonstrable complete three-level experience with safe robotics and copilot.
- Release milestone D (P14): reproducible deployable demo/pilot candidate; field validation is a separate operational process.

## Parallel owner-side business track (not a phase blocker for demo)

Discovery interviews, competitor scenario comparisons, producer letters of interest, research/industry contact, funding eligibility, local incorporation or immigration assessment remain owner-side evidence gathering. The implementation model must not fabricate these, initiate outreach without authorization, or make legal/funding claims. A pilot-facing feature requiring access that is not granted remains visibly unavailable with a working fixture adapter, not a fake connection.

## How to choose reading material

P00 starts from README, AGENTS, state, roadmap, architecture. Each later phase references the exact specs to read. Source navigation follows MODULE_MAP.md rather than opening all source. A phase report may link tests and decisions; older reports are not reread unless needed.
