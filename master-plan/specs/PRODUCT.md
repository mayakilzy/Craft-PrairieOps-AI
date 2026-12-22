# Product specification — stable scope and feature IDs

Read selectively. This file defines the target demo product and the production boundary. It is not a backlog for immediate implementation.

## 1. Identity and target

Craft PrairieOps AI, part of AgentCraft AgTech & Robotics. A single agricultural operational intelligence ecosystem, initially for commercial Prairie field-crop operations (wheat/durum, canola, lentils), service providers and equipment manufacturers, and regional research and administration. The first operational vertical is harvest resilience: feasible plans under disruptions, alternatives, costs, evidence. The long-term platform extends across other farm operations only after crop/operation-specific validation.

**Design proposition:** augment existing platforms and expertise, do not replace them or claim first-to-market. Real mathematical planning, transparent uncertainty, low-friction integration, data control, and service feedback. An end-to-end demo is a market validation instrument, not proof of savings or regulatory approval.

### 1.1 Audiences and roles
One identity may have memberships in multiple organizations. Organizations: FARM, INDUSTRIAL, REGIONAL, SYSTEM (AgentCraft administration). Membership role scoped to an org; organization switching never silently grants new access.

| Role | Capability |
|---|---|
| Farm owner/admin | Farm configuration, team, private data, consent, approvals, export/deletion request |
| Farm manager | Fields, assets, work, scenario calculation, decide/approve within delegated permission |
| Farm operator | Assigned work/observations, read approved plan, offline status entry; not approve cost/sharing unless delegated |
| Farm advisor | Explicit scoped read/observation access; no uncontrolled farm or regional visibility |
| Industrial admin | Own company/branches/members, services, inventory/capacity, authorized service interactions |
| Service dispatcher | Own requests/quotes/status, scheduling, operational impact shared by farms |
| Manufacturer analyst | Own machine catalogue, simulation, permissible aggregate analytics; not private farm records |
| Regional analyst | Public inputs, permitted aggregate read, regional scenarios/report; no farm identity drilldown |
| Regional admin | Own organization and analyst membership, authorized data products; cannot grant farm consent |
| Platform admin | Manage platform/configuration and health; metadata support access, not unrestricted farm data; auditable break-glass only if later justified |

Demo personas switch via explicit demo accounts/route, not production role escalation. No public registration impersonating another organization. Authentication default local demo seeded accounts; production auth choice is deploy configuration after review.

## 2. Farm portal feature contract

| ID | Capability | First usable behavior |
|---|---|---|
| FARM-01 | Farm setup | Name, region, timezone, user units, season; team membership and data mode |
| FARM-02 | Digital twin | Map with editable/imported field geometries, area, crop, readiness and work state; asset inventory |
| FARM-03 | Resource model | Machines, capabilities, rates and availability; operators, hours; storage/transport constraints; all units explicit |
| FARM-04 | Import/export | CSV/GeoJSON preview and validation; dry run; explicit commit; export own records |
| FARM-05 | Climate intelligence | Timestamped forecasts/observations; window candidate intervals and quality/freshness; stale/unavailable warnings |
| FARM-06 | Crop intelligence | Crop and recorded readiness including moisture/observations when available; versioned operational rules; unknowns not silently inferred |
| FARM-07 | Scenario lab | Branch baseline and alternatives; set outage, contractor offer, cost, probability/forecast; compare feasible schedules and cost assumptions |
| FARM-08 | Decision memory | Versioned snapshot, plan approval, reason, outcomes, evidence link; no fake realized savings |
| FARM-09 | Command center | Today/next horizon, risk alerts, field progress, resource state, action queue; drill into records |
| FARM-10 | Operator view | Assigned work, manual check-in/complete with timestamps, blockers, notes; no machinery command |
| FARM-11 | Offline | Read last authorized plan, queued observations, clear stale status, reauth/review conflict; no stale approval of shared/paid action |
| FARM-12 | Provider interaction | Request service from selected provider, inspect offers, accept/reject/cancel with approval; updated availability may produce new plan candidate |

### Farm workflow
Onboard organization -> define/import fields/resources -> enter current readiness and availability -> review forecast and warnings -> generate plan -> inspect feasibility, alternatives, costs -> approve plan version -> record actual operations -> optionally share scoped service request -> receive offer/estimated timing -> derive new plan candidate -> approve or decline -> record outcome. In all cases distinguish PREDICTED / MODELED / APPROVED / OBSERVED data.

## 3. Industrial portal feature contract

| ID | Capability | First usable behavior |
|---|---|---|
| IND-01 | Company and catalogue | Branches, service types, supported equipment types, capacity, regions |
| IND-02 | Service inbox | Only own targeted requests authorized by farm, timestamps, scope, urgency indicators |
| IND-03 | Offers | Create versioned estimated service/contractor offer, window, validity, cost and assumptions; human acceptance; no payment |
| IND-04 | Lifecycle | Requested/offered/accepted/in-progress/completed/cancelled/expired; authorized transitions; no unilateral commitment |
| IND-05 | Operational impact | Display farm-shared minimal consequence estimate, confidence, underlying consent; no entire farm twin |
| IND-06 | Service capacity | Staff/resource availability, branch time buckets, transparent scheduling/triage proposal respecting constraints and manual priority |
| IND-07 | Service metrics | Own requests, accepted/completed, estimated vs recorded duration, queue pressure, coverage. No fake customer savings |
| IND-08 | Manufacturer lab | Own equipment profiles, configurable capacity/rate/fuel assumptions, scenario comparison on synthetic or authorized workloads |
| IND-09 | Integration adapters | Generic documented adapter for authorized machinery/diagnostic signals; import/read-only; no proprietary bypass or unsupported fault diagnosis |

Manufacturer and dealer workspaces share base industrial domain but have separate permissions and presentation. Service provider can see only request-specific information. System does not create marketplace payments, insurance claims, enforce contracts, prescribe fixes or prioritize solely by customer willingness to pay.

## 4. Regional portal feature contract

| ID | Capability | First usable behavior |
|---|---|---|
| REG-01 | Public regional map | Configured regions (Saskatchewan demonstration), public geodata or labeled offline illustration; provenance |
| REG-02 | Risk observatory | Public/synthetic weather/context layers, trend/time filter; avoid field-specific prediction without evidence |
| REG-03 | Progress overview | Public data where suitable, or explicit synthetic values; contextual crop status, date, source, denominator/coverage |
| REG-04 | Public reporting | Export permissible region-level datasets with attribution, data mode and limitations |
| REG-05 | Participant signal aggregation | Opted-in, thresholded, region/time bucket summaries; direct identifiers and raw records never exposed |
| REG-06 | Resource pressure | Aggregated operational disruption and service wait indicators; suppressed sparse/dominant cells |
| REG-07 | Scenario lab | User-set representative inputs for regional weather/service-capacity stress comparison; not a province-wide forecast |
| REG-08 | Economic & sustainability observatory | Observed vs modeled values, coverage, count, prevented double counting; no environmental claims without measurements |

Regional portal must be usable even with zero participant farms: public context and explicitly labeled scenarios. Real public map data online is conditional on permitted source connection; offline fixture is not "live government data." Regional analysts cannot query individual farms, routes, machine positions, worker records or exact geolocation. No operational decision on behalf of the government, insurance determination, resource allocation, enforcement or public release from unvalidated indicators.

## 5. Shared intelligence and integration

| ID | Capability |
|---|---|
| GEO-01 | Spatial validation/normalization, map features and region membership |
| PRED-01 | Traceable window/risk baseline from confirmed observations, forecasts, rules; uncertainty/freshness; no unsupported predictions |
| PRED-02 | Train/evaluate adapter and calibration reporting; fitted models require sufficient lawful data and field validation |
| AI-OPT-01–03 | Feasibility, coverage/planning, disruption/replanning, hard constraints and unmet work |
| AI-SIM-01–03 | Isolated scenario branches, deterministic replay, optional probability-weighted outcomes |
| AI-ECO-01–03 | Decimal monetary calculation, sensitivity and break-even, observed-vs-modeled evidence |
| AI-RAG-01–03 | Curated approved source index, retrieval with verifiable source references, no fabricated citations |
| AI-EXP-01–03 | Structured decision reasons, assumptions/limitations, grounded language summary |
| AI-AGT-01 | Bounded specialist orchestration using typed read/computation tools; model not authority |
| INT-01 | Versioned events, adapter interfaces, idempotency and status |
| GOV-01–05 | Identity, org scope, permission checks, scoped consent/revocation, audit and safe aggregation |
| ROB-01–05 | Device registry, synthetic sensors/telemetry, simulator, read-only integration, explicit safety guard |
| DEMO-01–04 | Integrated workflow/reset/environment markers, end-to-end evidence, user experience |
| REL-01–05 | Configuration, repeatable deploy/run, backup/restore, pilot runbook, release report |

## 6. Demo acceptance scenario (canonical)
Use fixtures/ and phases P04/P05/P07/P10/P13 for precise assertions. Example: grain farm has competing field work, one combine outage, uncertain weather; compare a contractor availability offer against waiting; approve only by user; provider sees targeted request and returns quote/window/status; new version reflects actual availability assumption, not an automatic purchase; separate opted-in farms create thresholded regional signal. Show suppressed data when too few participants. Robotics simulator adds timestamped observations only, and shows simulated mission playback independent of real machinery.

## 7. Scope boundary: implementation vs pilot vs future

| Scope | Demo/release candidate | Later (data/partners/owner gate) |
|---|---|---|
| Harvest | Actual scheduling, economics, scenario engine on explicit data | Field calibration, agronomic rules for specific conditions, causal evaluation |
| Other field operations | Extensible domain operation types, optional manually logged work | Validated seeding/spraying/fertilizer/irrigation models, not fake controls |
| Weather/remote imagery | Adapter, cache, fixtures; optional authorized public data | Robust calibrated multi-source forecasts |
| Machine health | User-reported/authorized status, service effect | OEM-specific prognostics using validated failure/maintenance data |
| Regional | Public+privacy-checked aggregation and scenarios | Representative evaluation, institutional agreements, government procurement |
| Robotics | Educational simulated rover, read-only telemetry schema | Physical autonomy, field testing, independent safety engineering and applicable authorization |
| AI | Deterministic core, optional model with grounded summaries | Calibrated statistical models and deeper reasoning after appropriate evidence |

No misleading "coming soon" buttons masquerading as working features. Unsupported functions should be omitted or clearly marked not implemented; this plan deliberately avoids false completeness.
