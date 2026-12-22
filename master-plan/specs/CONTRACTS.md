# Domain and integration contracts

These are semantic contracts, not a demand to create empty classes for future phases. Implement entities when their phase owns them. Use consistent type/validation, scoped FK/queries, and migrations. Names may map to idiomatic code; preserve meaning.

## 1. Common types

- Id opaque (UUID recommended); timestamps UTC; local display via IANA timezone. All records private by default unless source publicly licensed or aggregate approved.
- DataOrigin: SYNTHETIC, PUBLIC, CONSENTED, DERIVED. Demo flag and source lineage distinct from origin; derived from synthetic remains demo/synthetic-derived. Provenance: source_id, collected_at/issued_at, ingested_at, valid_from/to (if applicable), quality/freshness, attribution/license ref, model/rule version, demo flag.
- Units: area_ac (acres), capacity_ac_per_hr, hours, tonnes (metric), distance_km, weather mm/Celsius, CAD decimal/cents. Choose canonical storage and conversion once (1 ac = 0.40468564224 ha); no silently mixing. Money rounded to cents at boundary. Probability in [0,1]; missing is null, not 0; validate finite, nonnegative capacities/costs.
- StateVersion integer monotonic or equivalent immutable snapshot/ref. Every plan/quote/consent mutation checks version. Changes generate event and audit where meaningful.
- API result either normal structured data or error with code, message, field details, correlation_id; distinguish validation, forbidden, conflict, stale, not_ready, no_feasible_full_plan, unavailable and optional adapter disabled. No secret or private payload in errors.
- Pagination limit/cursor; filter ownership first. Schema IDs can be adapted, but stable versioned API under /api/v1 or equivalent.

## 2. Entities and invariants (by module)

| Entity | Essential fields and rules |
|---|---|
| Organization | id, type FARM/INDUSTRIAL/REGIONAL/SYSTEM, display_name, demo_mode |
| User, Membership | user id/auth ref; org id, role, explicit permissions/delegation; active status; no self-promotion |
| ConsentGrant | owner_org, recipient_org or purpose REGIONAL_AGG / TRAINING (separate), data_scope, purpose, effective_at, expires_at?, revoked_at?, state_version; default deny |
| AuditEvent | actor, org, action, target type/id, time, correlation, minimal details/redacted |
| FarmProfile, Season | org_id, display_name, region_id, timezone, unit preference; crop season start/end; unique scope |
| Field | org_id, season_id, name, GeoJSON polygon/multipolygon SRID 4326, area and area source, crop code, region assignment, state; validate geometry; retain manual area and derived area separately |
| CropReadiness | field/season, ready/not_ready/unknown, observed_at, optional moisture_pct/notes, confirmed_by, source; human-confirmed or validated rule, not assumed |
| Machine | org_id, equipment id/type/name, supported ops, productivity rate and unit, optional fuel/cost, active/availability state; optional vendor id only with permission |
| Operator | org_id, id, role/capability, availability intervals, max working time derived from user-defined rules and applicable validated constraints; protect personal data |
| ResourceAvailability | resource, start/end UTC, available/unavailable, cause (limited), source, version; intervals nonnegative, overlaps reconciled explicitly |
| Storage/Transport | org_id, type, capacity tonnes, occupied/usable, status, transfer/haul assumptions; no over-capacity plan |
| WorkTask | field, operation HARVEST initially, required_area_ac, remaining_area_ac, readiness, earliest/latest permitted window(s), required capability, priority/soft deadline, status. No negative/over-completion |
| Observation | org, associated field/equipment/device/operation, type, typed value/unit, observed_at, provenance, approval/status, notes |
| WeatherSignal | region or coarse location, issued/valid time, forecast vs observed, fields (precip probability, rainfall, temp etc), provenance, quality; no unsupported exact field guarantee |
| WorkWindow | field/task, allowed candidate time slots, source/rule IDs, confidence/unknown, hard/soft classification, reasons; user-confirmed constraints for execution |
| Disruption | org, affected resource/task, time interval, cause category, severity, source, state; never automatically override safety |
| PlanSnapshot | org, input refs + immutable normalized values or reproducible version refs, horizon, solver version/config, data quality, created_at |
| Plan | snapshot_id, version, candidate/approved/superseded/withdrawn, assignments, unmet work, warnings, objective, feasible, created; no mutation of immutable approved snapshot |
| Assignment | task, resource, operator (if required), slot start/end, assigned area/quantity and optional movement/haul/storage, constraints evaluated |
| Scenario | parent snapshot, assumption changes, probability set if applicable, unique branch id, provenance/demo, no mutation of baseline |
| CostBreakdown | scenario/plan, currency, operating/contractor/transport/drying/penalty categories (as supported), modeled expected loss range, assumptions, omitted costs; no double counting |
| DecisionRecord | plan version, approved_by/timestamp, rationale, alternatives, status; outcome recorded separately |
| ActualOutcome | observation/events, actual hours/cost/areas, evidence ref, observed vs estimated, review; no causal savings assumed |
| IndustrialProfile | org, branch, type manufacturer/dealer/service, region, services/capabilities; contact only with authorized scope |
| ServiceRequest | requester farm, targeted provider org, scoped asset label/type and need, chosen time range, optional impact summary, consent reference, state/version, no raw twin |
| ServiceOffer | request id, provider, service/contractor type, cost, currency, estimated availability/window, expires_at, assumptions, status/version; no actual payment/booking |
| ServiceStatus | authorized lifecycle transitions, estimated/observed distinction, version, updated_by; completed doesn't automatically mean repaired |
| CapacityBucket | provider branch, resource type, time interval, available slots/estimate, license/scope |
| EquipmentProfile | manufacturer own model/equipment capabilities with rates assumptions, permitted input workload scenario; not verified OEM specification unless provenance |
| Region | id/code, name, allowed geometry, version/source; region membership derived carefully |
| PublicDataset | source, version, license/attribution, query coverage, refresh/failure state, mode |
| RegionalAggregate | region_id, fixed period, metric, value or suppressed, distinct participant_count or suppression label, coverage/denominator, origin, consent eligibility/revision, dominance check, method_version; NEVER identifiers/precise fields |
| RegionalScenario | representative inputs and assumptions, result/ranges, method, data scope, explicit modeled flag |
| KnowledgeDocument/Chunk | source/owner, title, revision, access scope, license, approved status, content/hash, locator/section; no unauthorized cross-tenant retrieval |
| Device | org, safe device id/name/type, demo/educational flag, allowed telemetry types, token hash or simulated auth, active |
| TelemetryEvent | device, observed_at, typed measurements/unit, sequence/idempotency, provenance, optional simulated coordinates; reject unrecognized/invalid data |
| SimMission | sandbox only, grid/waypoints, virtual speed/steps, obstacle map, state, no external actuation; no actual vehicle commands |

## 3. Service lifecycle and approvals

- Request: DRAFT (private) -> REQUESTED (send to selected provider with specific active grant) -> OFFERED (one or more offers accepted for review) -> ACCEPTED (farm authorized human chooses exact unexpired version) -> IN_PROGRESS (authorized provider) -> COMPLETED; terminal CANCELLED/EXPIRED where valid.
- A provider can withdraw/update its own unaccepted offers; new version requires fresh acceptance. Accept is an internal demo workflow only; no payment, external commitment or automatic dispatch. Provider status update cannot alter approved farm plan.
- A revoked/expired grant blocks future access/sharing and cancels/limits pending interactions according to clear policy. Preserve minimal authorized records required for audit/service history; do not silently claim deletion of lawful records. In demo implement immediate revocation of shared view, block new actions, mark request access revoked; farm retains own record. Regional recomputation excludes withdrawn eligibility where feasible, documented.
- Plan states CANDIDATE -> APPROVED -> SUPERSEDED/WITHDRAWN. No automatic approval. Approval requires current authorized role, exact version and no hard infeasibility. A partial feasible plan may be approved only with explicit acknowledgment of unmet work; do not pass it off as complete.

## 4. API surface (logical operation groups; specify schemas/paths in code at phase)

| Group | Minimum endpoints/actions |
|---|---|
| health/setup | GET /health, /ready; version and seed status |
| auth | sign-in/session, sign-out, current memberships, switch org |
| governance | grants create/list/revoke (own), audit scoped read, export request |
| farm | CRUD profiles/seasons/fields/resources/tasks/observations, import preview/commit, export |
| signals | get current/historical sources and window/quality, refresh adapter on authorized action, record readiness |
| plans | create snapshot/generate plan, list/detail, scenario fork/run, compare, approve exact version, record outcome |
| industry | own catalog/capacity, send request, list authorized role-specific requests, create/update offer, accept/decline, status transition, cancel |
| regional | regions, public datasets/reports, aggregate query with fixed region/period/metric, scenario run/export |
| knowledge/copilot | authorized document management, query with citations, structured explanation, tool registry |
| robotics | create/register simulated device, ingest authorized telemetry, query telemetry, start/step/reset simulated mission |
| demo/admin | authorized seed reset for isolated demo only, status/mode, logs/health not private record dumps |

Use REST/JSON strongly typed schemas, or equivalent clearly documented; server-side validation mandatory. P00 create schema docs/OpenAPI if stack supports. API tests use actual handler + real scoped persistence for tenant and service operations; mocks only external source boundaries.

## 5. Event contracts

Envelope: event_id, event_type, schema_version, organization_id/scope, occurred_at, correlation_id, causation_id?, resource_ref, resource_version, minimal typed payload, demo flag. Store once transactionally, idempotent consumer on id and version.

| Event | Producer -> consumer | Effect |
|---|---|---|
| farm.field.updated / farm.resource.updated / farm.readiness.updated | farm -> planning | mark affected snapshot/plan outdated; optional candidate regeneration |
| signal.forecast.updated | signals -> planning, regional public | invalidate relevant model/forecast reference only |
| farm.disruption.recorded | farm -> planning | recompute-needed |
| plan.candidate.generated | planning -> decision/workspace | new immutable candidate |
| plan.approved | decision -> farm | read-only plan for operators |
| service.request.sent | farm/industry -> targeted provider | scoped request only |
| service.offer.created / service.offer.updated | provider -> targeted farm | new offer/version; no approval |
| service.offer.accepted / service.status.changed | authorized parties -> planning | availability assumption/version change, alert/replan candidate; do not execute/book |
| consent.changed | governance -> industry/regional/copilot | invalidate cache/eligibility and shared views |
| outcome.recorded | decisions -> impact aggregate | eligible contribution if consent and methods allow |
| telemetry.observed | robotics -> farm observation inbox | staged read-only observation, never machine commands |
| aggregate.rebuilt | regional -> regional portal | privacy-safe metrics with method/coverage/version |

Outbox retry must not double-count event or create duplicate request. Tests on event idempotency, ordering/dedup and stale versions. Sensitive computation happens in authorized module; regional consumer gets vetted contribution only, not private rows.

## 6. Data errors/invariants

- Do not coerce absent weather or moisture to safe prediction. Mark UNKNOWN; allow user to manually supply and confirm relevant assumptions; display quality.
- Do not generate work on an ineligible/safety-closed field or unavailable resource. Show unmet tasks + reason if no complete plan.
- No negative areas, capacity, cost/probability values; reject invalid geometry; exact area tolerance explicit.
- Prevent duplicated work, double booking, overrun of machine/operator/transport, and storage overflow (or explicit omitted constraint if not available, never silently claim full feasibility).
- Report modeled vs observed vs public independently. All finance and sustainability figures trace to assumptions and evidence; unvalidated values cannot be labeled real savings/verified environmental impact.
