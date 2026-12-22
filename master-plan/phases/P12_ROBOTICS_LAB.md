# P12 — IoT and Robotics Lab (educational sandbox)
Prerequisite P11 APPROVED. Read specs/ENGINES.md robotics section; specs/CONTRACTS.md; specs/DATA_GOVERNANCE.md; specs/UX.md; fixtures/telemetry_case.json.
## Implementation
1. Implement simulated device registry scoped by org, active state, allowed types, token hash or test auth, unique event ID/time. Read-only ingestion normalizes units, rejects invalid/unknown measurements and future/out-of-range timestamps according to documented test config; store provenance, demo flag. Idempotent retry. Device credentials cannot read other devices or run actions.
2. Create telemetry dashboard with sequence/time/rate units, quality and time series; map only simulated coords or authorized coarse data, stale/invalid warnings. Authorized read-only adapter interface for future hardware; no live integration required. Map valid telemetry to staged observation inbox, not readiness or approval.
3. Implement purely virtual grid-based mission simulator: fixed start/goal, obstacles, one-step execution, virtual battery/time if chosen, pathfinding, stop/reset and dynamic obstacle update -> replan or safe stop. Use reproducible BFS/A* with four-neighbor motion, no external I/O or motor commands; no real GPS mission export. Display track/path/steps/reason and simulation badge. 
4. Integrate lab as farm/educational sandbox feature with safe simulated field-like scenario; copilot may explain results read-only. Preserve separate permissions and no real-world mechanical safety claim.
## Deliverables
Functional telemetry ingestion and educational robotics visualization with measurable simulator tests.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P12-T01 | valid event plus duplicate ID, wrong unit, invalid value | accepted once, invalid rejected; correct units and provenance |
| P12-T02 | wrong device token/cross-org read, inactive device | denied |
| P12-T03 | synthetic valid measurement becomes observation | staged only; no plan/ready approval or real actuator side effect |
| P12-T04 | grid fixture start→goal | shortest 8 steps; no obstacle/out-of-grid cell |
| P12-T05 | dynamic obstacle makes goal unreachable; stop/reset | safely stops with reason; reset works |
| P12-T06 | inspect outbound interfaces and simulate request for movement | no real commands/hardware transport; all motion virtual |
## Stop
Any real robot deployment, teleoperation, firmware or machine control excluded. Run relevant regressions; report simulator/telemetry test outputs and limits. Stop.
