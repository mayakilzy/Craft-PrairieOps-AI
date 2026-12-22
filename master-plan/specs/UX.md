# UX specification — one original, professional product

Product identity: Craft PrairieOps AI / AgentCraft AgTech & Robotics. Practical agricultural-industrial look: deep forest green, neutral slate, ivory background, amber warnings, accessible severity colors plus labels. Original layout; do not copy incumbent UI. Use realistic licensed imagery only when useful, vector maps or actual source layers for geographic data. No decorative dashboards or filler numbers. Data origin and freshness are essential, not optional branding.

## 1. Shared shell and onboarding

- Login locally seeded accounts in demo, clear DEMO/SYNTHETIC label persistent. Production mode must not expose demo switch or reset. Org switch dropdown only authorized memberships.
- Responsive nav for each portal. Shared breadcrumbs, search/filter where needed, visible status/errors, skeleton/empty/loading states. Route to permission-denied with explanation and no data leak.
- First-use guided sequence (create/select season, fields, machines/operators/storage, readiness, review data quality, plan). Start sample data with user-approved isolated demo seed. No paid plan/account required.
- Show time horizon/timezone, units and user preferences; support metric/acres consistently. English first, i18n strings centralized; add translations only when approved; no mixed hardcoded user-visible strings.
- Accessible labels, keyboard navigation, focus, table/map alternative lists, responsive cards and readable graphs. Severity conveyed via text/icon not color alone.
- Export scoped CSV/JSON/printable result with data origin, timestamp and assumptions. Actions confirmation only for destructive/share/approve/commit; avoid endless modal prompts.
- Clear "calculated", "estimated", "observed", "public", "synthetic" states. Failed API adapter shows last known status with stale warning, not dummy value.

## 2. Farm Portal (P02–P06)

Routes may be adapted; required views/actions:
1. Command Center: farm/season selector, next horizon, work completion actual vs scheduled, asset availability, data quality, alert queue, action "Generate plan / Review alternatives"; each number opens source record or appropriate scoped detail.
2. Digital Twin: map + accessible fields list, drawn/imported field boundaries, crop/area/readiness, active season, add/edit/archive, validation result. Import CSV/GeoJSON wizard: choose file -> map/validate -> error rows and preview -> commit confirmation -> result; no changes on preview.
3. Resource Center: machinery table with capability/rate/unit/status; operators and manual availability; storage/transport assumptions; enter disruption with interval/source; attach cost assumptions. Input validation and conflict response.
4. Weather/Crop: timeline of candidate vs confirmed work intervals, source issued/valid times, unknown/stale; readiness observation form and rule assumptions including validation status. Do not imply satellite-derived crop readiness.
5. Planner: horizon/inputs and missing constraint review, run real engine, schedule timeline/list/field, assignments/acreage, unmet reasons, solver status and verified constraints; show change vs prior version; edit assumptions and regenerate. No operator task if unapproved. Manual override must re-validate hard constraints.
6. Scenario Lab: branch baseline, change outage/contractor/availability/windows/cost/probability; run comparison and sensitivity; baseline immutable; show assumptions/omissions. View monetary breakdown and choose candidate for approval.
7. Decision Memory: list plans versions, approval status, reason/evidence, observed outcomes form; export one report, no invented savings.
8. Operator mobile: assigned approved work, check-in, manual area/hours completion/issue, view offline badge. Queue observation with idempotent sync and conflict UI. No actual vehicle controls.
9. Service Requests (P07): choose provider and what to share, explicit grant summary; create request, offer details cost/expiry/estimated timing, accept/decline/cancel; status update, replan candidate; revoke share. No payment or guaranteed repair.

## 3. Industrial Portal (P07–P08)

- Home: own organization/branch, request count/aging, capacity status, own metrics and source data, no competitor/other farm raw views.
- Service Inbox: targeted request cards/list, limited shared asset label/type, requested window and impact summary, consent expiry; detail shows permissible data only.
- Offer editor: set service type, cost CAD, estimated availability/expiry, assumptions and limitation; save version, update/withdraw; explicit status. No automatically accepted work.
- Dispatcher: capacity calendar/list; candidate priority and scheduling with reasons and feasible resources; manual confirm internal service schedule. Display unresolved conflicts and unknown estimates.
- Catalogue and manufacturer lab: own equipment profiles/rates, compare representative workloads with scenarios (time/fulfilled area/operating cost assumptions). Demo workload synthetic; no claim mechanical performance certification.
- Service/analytics: response/service wait estimates vs realized timestamps, count, missing/coverage; printable own report; scope/filter authorized only.

## 4. Regional Portal (P09–P10)

- Overview map: configurable region/time, independent public context layer (provenance) and participant aggregate layer (opt-in/suppression). No exact farm pin, worker, equipment or service request identity.
- Risk Observatory: regional weather/context signals, limitations & stale badges; filter fixed configured time/regions. Public map remains useful even when no private contributions.
- Progress/Operational Pressure: sample counts, scope/coverage, method version, observed vs estimated; suppression cell says insufficient/unsafe cohort, no hidden raw detail in network payload.
- Regional Scenario Lab: explicit representative assumption entries, compare baseline/shock, no automatic generalization. Export modeled outputs labeled scenario.
- Economic/Sustainability Impact: observed only when valid evidence; modeled separately; show metrics definitions, denominator and missingness; no speculative CO2 claims.
- Source registry/report export: public data license attribution and eligible aggregates only. Role cannot override farm consent or aggregation threshold.

## 5. Copilot / explanations (P11)

Context-aware side panel or route: question input, current org/selected records visible, answer from actual computed objects, sources with title/revision/locator, warning/limitations and "Open plan / Run scenario" links. Model disabled: rule-based explanation and scoped retrieval still useful. Any write request transitions to proper UI approval, not automatic action. Unknown, stale or permission-blocked answers explicit. No simulated assistant conversation with prefilled hard-coded outcomes.

## 6. Robotics Lab (P12)

- Device list, simulated registry and telemetry feed, data origin and sample sequence/time.
- Grid/visual mission playback with keyboard-accessible start/step/reset, obstacles and virtual path/battery; all actions update simulator state only.
- Telemetry charts for observations, validation errors, duplicates, stale/connection state; source tags. Send to observation inbox only through role scope and staging.
- Clearly separate "Simulation / educational prototype" from equipment integration; no real actuator control.
