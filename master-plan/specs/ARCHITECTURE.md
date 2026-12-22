# Architecture — lean modular design

## 1. Default stack and alternatives

Recommended implementation: a TypeScript React/Vite web application (one responsive shell, three portal route groups), Python FastAPI backend, PostgreSQL with PostGIS for spatial queries, SQL migrations using Alembic or equivalent, pytest and frontend unit/E2E tests. Use one primary datastore. For dev use Docker Compose or documented native setup; select and pin versions at P00 after checking environment compatibility. Use simple package managers with locked dependency files. No cloud lock-in, enterprise licenses or paid accounts required for demo.

Why this default: typed contracts, Python numerical/geospatial tooling, common web technology, simple deployment. If the implementation environment requires another equivalent stack, record a short decision note and keep behavior/tests identical. Avoid technology churn. Use a deterministic greedy baseline + constrained optimization (e.g. MILP/CP-SAT through one library if practical); no solver service just for branding. PostGIS is useful for spatial validation/query; local simpler GeoJSON processing is acceptable in P00 if documented and migrated or justified at P02. Production selection of external data/model provider is conditional.

## 2. Logical repository layout (adapt existing code rather than duplicating)

- web/: app shell, routes/farm, routes/industrial, routes/regional, routes/robotics, shared components, typed API clients; build once.
- api/: application entrypoint and common infrastructure, modules:
  - identity, governance (memberships, consent, audit, policies)
  - farm (fields, seasons, resources, tasks, observations)
  - geospatial, signals (forecast/rules/provenance)
  - planning (constraints, baseline, optimizer, scenarios, resource availability)
  - economics (cost/sensitivity), decisions (snapshots/approvals/outcomes)
  - industry (catalog, requests, offers, capacity, manufacturer simulations)
  - regional (public data, aggregates, scenario/reporting)
  - copilot (knowledge retrieval, typed tool orchestration, explanations)
  - robotics (device registry, simulator, ingest observations)
  - integrations (adapter interfaces, event/outbox, imports)
- migrations/: forward schema migrations, seed is separate; tests/: fixtures, unit, integration, e2e; scripts/: setup, seed, verify phase, smoke, backup (when needed).
- docs/: thin module map, decisions, phase reports, runbook. Preserve master-plan files or move them intact once with links updated.

Each domain module owns its models, business behavior and tests; share primitives (units, timestamp, money, data source, errors) rather than duplicate. UI shares standard components but portal routes have role-specific features. Avoid circular imports; reusable math is pure code, API handlers orchestrate, DB queries are scoped in domain access layer.

## 3. Data flow and topology

```mermaid
flowchart TB
  F[Farm Portal] --> API[Unified authenticated API]
  I[Industrial Portal] --> API
  R[Regional Portal] --> API
  L[Robotics Sandbox] --> API
  API --> POL[Identity and Governance]
  API --> DOM[Domain modules]
  DOM --> CORE[Planning / Simulation / Economics / Signals]
  DOM --> DB[(PostgreSQL + spatial data)]
  DOM --> EVT[Versioned internal event/outbox]
  EVT --> DOM
  EXT[Public / consented adapter sources] --> AD[Validated integration adapters]
  AD --> DOM
  DOM --> AGG[Privacy aggregation boundary]
  AGG --> REG[Regional materialized metrics]
  REG --> API
  CORE --> COP[Grounded explainability / Copilot]
  COP --> API
```

There are no unrestricted data arrows between organizations. A farm scope can write own information, and explicitly share a service payload with a targeted provider. Regional projections use safe aggregate queries and never expose raw participant tables. Public adapters are independent of participant consent.

## 4. Lean event mechanism

Use a synchronous domain command + transactional persisted event/outbox where useful. Event payloads contain no secrets or unnecessary private data. Process idempotently using event_id, correlation_id and version; no message broker initially. A simple scheduled worker/CLI may drain pending outbox with retry/backoff; a small in-process component is acceptable for local tests. Add a separate service/queue only after measured need. Never publish event before transaction commit; a failed consumer is retried, does not silently drop.

For a changed farm state, rule/forecast/resource version or accepted offer, emit a recompute-needed event (never auto-approve). Derive scenario from immutable/current snapshot and keep old approved plan. Users see stale-plan banner when appropriate.

## 5. Tenant/data boundaries

Every private domain entity includes organization scope, and all API operations authorize membership and capability from trusted auth context. A client-supplied org ID is not sufficient. Cross-org service views are generated from authorized shared record, with recipient and purpose, not general joins to farm data. Regional aggregates are stored or generated from consent-bound eligible records with group suppression. Platform-admin metadata is separate; any support exception needs a scoped audit. Test direct ID guessing, different orgs, stale consent, frontend hidden button vs backend enforcement, and demo/prod isolation.

## 6. Versioning & time

Use canonical UUIDs or consistent opaque IDs, explicit schema_version, created_at/updated_at UTC ISO-8601, org-local display timezone (e.g. America/Regina). Monetary CAD Decimal or integer cents, never binary float as final currency. Area/rate conversions explicit; store canonical units (recommend hectares and SI, or acres for domain plus exact conversions; choose one in P00 and document). Time slots are UTC instants; display local. Date-only season isn't a timestamp. Concurrency uses version/ETag-like checks on plans/consent/offers; duplicate/incompatible events are safe failures.

## 7. Nonfunctional design

- Resilient: handle timeout, missing, stale, corrupted inputs, no feasible plan. Do not display stale as live.
- Testability: deterministic seeds, injectable clock/data adapters, no external live API in CI. Use fixtures not hard-coded branch paths.
- Performance: cap demo horizon/data size and show progress; paginate maps/lists and queries. Benchmarks in QA, not fake SLA promises.
- Accessibility and responsiveness: keyboard, focus, contrast, map textual alternatives, screen-reader names, units/labeled fields.
- Observability: structured logs with request/correlation id, warnings, timing and errors; no raw private data/keys; basic health/readiness and job status.
- Cost: optional LLM and external network disabled by default; no paid service mandatory; avoid excessive embeddings, large duplicated datasets.
- Security: parameterized queries, server authorization, schema validation, CSRF as relevant auth mode, safe file upload limits, rate limits as needed, dependencies review. No unrestricted outbound requests or arbitrary tool invocations.
- Offline: cache only authorized minimal plan/reference display, not raw secrets; queue explicit observations with unique id and version; on reconnect validate current permission and conflicts. No offline acceptance of service or consent requiring live authorization.

## 8. Context-size control

P00 creates a short MODULE_MAP.md with one entry/module: purpose, entrypoints, owned models/contracts/events, tests, dependencies. Update relevant entries only. Phase files remain separate. Use narrow git diffs and test output. Keep functions cohesive, do not turn one file into all controllers/logic/UI. Suggested review prompts if a file exceeds ~400 lines or a function ~80 lines: can responsibilities be split usefully? These are soft review signals, not mandatory refactor thresholds. Avoid duplicated types by sharing contract schemas or minimal generated clients only if useful; no enormous auto-generated client commit. Keep long raw data out of model context and repository; reference provenance and compact fixtures.

## 9. Design-change policy

A small design change can be made within phase when it preserves scope, data/safety boundaries and measurable behavior. Use a brief decision note (templates/DECISION_NOTE.md) when meaningful. Escalate only if changing public contract incompatibly, removing a promised capability, external irreversible action, cost/security or a phase gate. No giant architecture constitution. If implementation finds a better simple approach, adopt it and rerun relevant tests.
