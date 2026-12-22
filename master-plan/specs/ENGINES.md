# Shared intelligence engine specifications

Principle: the word "AI" does not excuse false results. Implement the full pipeline using deterministic computational engines, validated data transforms and optional statistical/LLM components. Demo behavior is fully reproducible without internet or API key. Do not build a separate service for every engine; these are responsibilities inside the modular core.

## 1. Geospatial intelligence (P02/P09)

Inputs: GeoJSON feature, source CRS, field/region ID and season, user-entered area and units. Validate geometry type, valid finite lon/lat, closed rings, non-self-intersection, positive area, reasonable extent (do not assume all clients local), valid supported CRS. Preserve original/import metadata. Compute area with a suitable projected/equal-area/geodesic method; do not calculate acres as degrees squared. Display declared vs derived area and warn according to a documented sensible tolerance (demo default 5%; confirmation required if divergent, not universal surveying error). P02 selection of DB spatial library is implementation detail.

Outputs: normalized geometry, computed area, validity, region code from configured public or synthetic geometry, bounding box, map display, source and status. Overlap can be legitimate across seasons: warn potential duplicate within active season, allow intentional overlap only after review; don't double-count active jobs. Region membership for aggregation is declared/validated coarse region; no leakage of exact polygon outside owner. Map missing basemap still shows local vectors/text, attribution/source. No inference of private ownership from public crop inventory.

Regression: invalid polygon rejected; imported same file recognized; preview changes nothing; exact synthetic area fixtures use declared area for planning rather than unvalidated shape-derived area.

## 2. Climate and crop readiness / prediction (P03)

### 2.1 Data adapter protocol
Normalize forecasts/observations with source, issued_at, valid interval, location/coverage, variable, value+unit, forecast/observed, quality, expires_at and demo flag. Inject clock. Adapter modes: SYNTHETIC fixture, PUBLIC (optional authorized connector), UNAVAILABLE. Cache last valid sample and attach retrieval/error status; no silent synthetic fallback under PUBLIC badge.

### 2.2 Window/risk baseline
This is decision support, not agronomic certification. Rule record fields: rule_id, version, operation, crop applicability, inputs and units, thresholds/conditions provided by authorized user/advisor or cited approved source, hard/soft classification, validation status, limitations. Do not invent universal moisture/wind/weather thresholds or crop loss coefficients. Demo fixtures use illustrative rule assumptions, visibly labeled. Confirmed readiness + allowed window set are required for execution-oriented assignment. Forecast-derived candidate windows are explicitly uncertain estimates; low confidence/unknown never automatically creates a hard permit.

Algorithm:
1. Normalize each hour or chosen slot to horizon UTC; check allowed readiness, hard closures, freshness, relevant data and coverage.
2. Reject invalid input. For each slot return ELIGIBLE (candidate given configured rules and role approval), INELIGIBLE, or UNKNOWN, plus reason codes; preserve source and version.
3. Group adjacent slots for display; distinguish user-confirmed boundaries from inferred scenarios.
4. Compute simple risk signal from explicit rule conditions and user/scenario inputs, not a fake statistical probability. If probability provided by a source, preserve what event it refers to; never equate rain probability to crop-quality-loss probability without calibration.
5. If signal missing/stale, mark affected estimates, do not present fresh; allow safe manual hypothetical scenario with new provenance and clear confirmation.
6. On changed signal/availability, mark old candidate/approved plan as outdated and show a candidate replan. Do not silently change approved work.

### 2.3 Statistical prediction capability
P03 must provide a real evaluation component (data ingestion, chronological split, simple baseline, metrics and held-out results on synthetic labeled data). For classification use a transparent baseline, e.g. empirical rate or logistic model with sufficient data; report Brier score = mean((p-y)^2), MAE for continuous errors if applicable and coverage. Synthetic training/evaluation demonstrates mechanics only, not local prediction validity. Never leak future observations into predictors. Archive forecast issued_at for true backtest; if only actual weather available call it retrospective stress simulation. Fit/retrain real model only with permission, sufficient sample, validation by crop/region/time and advisor. Save version, feature definitions, seed, data lineage, train/test partition and limitations. If data insufficient expose NOT_VALIDATED or INSUFFICIENT_DATA; not fake accuracy. The operating planner does not depend on model fitting.

### 2.4 Crop readiness
Collect confirmed ready/not ready/unknown and relevant observations (type/unit/time/source). Display moisture/photo notes, not arbitrary disease diagnoses. Public map indicates possible historical crop classification, not readiness. An advisor/manager may confirm limited rules. Rule engine never authorizes spraying, chemical dosage, machine movement or safety override.

## 3. Optimization / harvest planning (P04)

### 3.1 Problem representation
Input snapshot: time horizon start/end UTC, slot_minutes (demo 60, configurable), tasks (field, remaining area, eligible slots/readiness, priority, rates/capability, optional destination), machines (capabilities/capacity), operator availability/capability and user-specified max scheduled hours, travel/setup times when included, haul/store constraints when included, known disruptions, versioned assumptions and unknowns. Use discrete slot assignments, allow split work across slots; no multiple machines on same field in same slot in initial model (explicit limit). Use conservative rounding for travel duration and quantities; documented tolerance on numeric calculations. Defaults for omissions must be explicitly listed; missing critical constraints block execution-ready approval rather than make a false feasibility claim. Demo fixture can explicitly say storage/transport unconstrained for test; actual use requires representation or reviewed limitation.

### 3.2 Hard constraints
- slot in horizon and user-confirmed allowed work window; field readiness confirmed for execution mode; no forbidden/unknown slot unless explicit modeled scenario with warning and not execution-ready.
- positive work; total <= remaining area; no duplicate operation/work beyond necessary work; one machine and one required compatible operator available per assignment; no simultaneous booking (including travel/setup); operator time within configured limit; no overlapping use of transport/storage beyond supplied capacity.
- task-machine compatibility; machine capacity × slot duration; transition/setup travel and route restrictions when supplied.
- no exceeding said storage and haul quantities; yield conversion uses explicit input and no hidden estimate.
- accepted provider availability is a plan assumption with expiration/version, not automatic reservation. Expired offer not treated as available.
- hard constraint verifier independent of solver's reported success. If proposed assignment invalid, reject and report error.

### 3.3 Objective and solution behavior
Implement a deterministic baseline: priority/earliest close, available matching capacity, then tie by stable ID. Implement improvement engine with one appropriate optimization library or transparent search where small instances; choose lexicographic objective:
1. maximize weighted fulfilled acreage (provided priorities; default equal) within hard windows;
2. reduce soft tardiness / avoidable resource or travel cost when inputs supplied (document weighting/scale); deterministic tie-break stable ID.
After P05, economic comparator can rank candidate feasible plans using explicit scenario cost/risk; not necessarily global optimal expected loss. Do not claim mathematically optimal unless solver reports proven optimum. On timeout report best verified feasible solution + status/limit; if no complete solution show feasible PARTIAL or no-work result with unmet reasons; no fabricated scheduled work. Record solver name/version, objective value, horizon, data exceptions and execution readiness.

### 3.4 Replanning
Fork snapshot, apply typed assumption changes (disruption, readiness, resource/availability, cost), retain old approved plan and actual progress so already performed work is not scheduled again. Version input and result. Optionally penalize unnecessary churn (soft objective; not override feasibility). Compute added/removed/reassigned tasks, remaining, feasibility, reason codes. Never auto-approve, send offer or actuate.

### 3.5 Reference fixture
See fixtures/planner_case.json. At 4 × one-hour slots, one 40 ac/hour combine, two tasks of 80 acres each: F1 eligible only slots 0–1, F2 0–3, same operator constraints. Baseline completes both in 4 slots. Outage slots 1–2 leaves 80 acres possible (F1 40, F2 40), 80 unmet; adding a contractor machine AND compatible operator slots 1–2 restores full 160. Exact assignments may differ if valid equally good tie, but fixture expected coverage and constraints must hold. Test unavailable/invalid rate/overlapping operator/no slots/partial, then randomized small cases checked by verifier. On same input with same version and deterministic seed, output reproducible apart from ids/timestamps.

## 4. Simulation engine (P05/P08/P10)

Pure simulation branches with immutable baseline snapshot and parameter changes; each scenario records original snapshot ID, assumption overrides, engine version and seed if stochastic. No mutation of live records or approved plans in simulation. Modes:
- deterministic what-if: different availability/window/capacity/priority/cost/contractor option; run planner.
- discrete uncertainty: user-defined mutually exclusive scenarios with probabilities summing to 1 (validate tolerance; do not silently normalize); calculate each alternative's modeled cost/loss/outcome, weighted expected value and min/max/quantiles only when supported. Avoid independence assumptions and double counting correlated effects.
- sensitivity: parameter ranges / alternative cost / probability grid, show break-even conditional on inputs; no fake predictive uncertainty.
- industrial equipment lab: same representative workload with equipment profile A/B, explicit capacities/availability/costs, compare completion/time/cost; no mechanical stress/durability claims without physics models or testing.
- regional scenario: coarse representative counts/acreage per eligible region, user-supplied changes in available hours/capacity, compare modeled totals or coverage; preserve scope and do not extrapolate to entire province automatically. If using observed per-farm metrics require aggregation gate; no reconstructing individual data.
A user can compare, rename, save/export with input assumptions, reset/discard. Scenario outcomes labeled MODELED/SYNTHETIC where relevant. Plans only become approved through separate authorized action.

## 5. Economics and decision memory (P05/P10)

### 5.1 Arithmetic and semantics
Currency CAD, exact cents or Decimal; validate finite/nonnegative cost, probability [0,1], explicit quantities/rates. Cost categories: incremental labour/hours, fuel/distance where provided, service/rental, hauling, drying/handling where allowed, other explicitly entered, penalty/loss estimate (not verified). Fixed costs included only if comparing scenarios consistently. Avoid counting cost/time same event twice. Each modeled output includes assumptions, omitted/unavailable items, source, method and range; no hidden defaults for yield/quality loss.

For alternative j and mutually exclusive outcome scenarios s:
expected_cost_j = sum_s p_s × (incremental_cost_j,s + modeled_loss_j,s).
For illustration only, one conditional loss event:
expected_loss = p_event × exposed_area_ac × assumed_loss_CAD_per_ac.
Total = additional fixed/service costs + expected_loss + other non-duplicated modeled costs.
Difference = baseline expected cost - alternative expected cost. Positive is modeled advantage, not realized saving. Loss event probability refers to defined damaging outcome, not merely rainfall unless validated.
Break-even probability where other costs equal: added cost / ((baseline exposed - alternative exposed) × unit loss), if positive denominator; if outside [0,1], state no feasible break-even within probability range. Use sensitivity low/base/high or grid; don't report undefined as zero.

Fixture fixtures/economics_case.json: baseline 400 acres exposed; alternative 100; p=.40; 40 CAD/ac conditional loss; service 3500 CAD. Expected baseline 6400; alternative 5100; advantage 1300; break-even 0.291666...; if no event baseline 0 and alternative 3500. At p=.10 baseline 1600, alternative 3900, advantage -2300. Respect cents rounding; probability display approximate. Do not falsely tie these exposed areas to planner fixture unless separate input scenario explicitly defines them.

### 5.2 Decision record
Save immutable normalized snapshot/ref, candidate alternatives + assumptions, selected plan ID and version, approving role/time, explicit partial/unknown acknowledgment, rationale and observed outcome. Track actual work, actual service/expenses or measured fuel/time, evidence type (user entry vs invoice/sensor with permission), and provenance. Show predicted/modeled vs observed separately; difference in observed records may not prove causality. A realized avoided loss requires documented comparator and methodology; do not label modeled difference as realized. Avoid duplicate events, handle corrections with new version.

## 6. Industrial capacity and operational impact (P07/P08)

A service request contains farm-selected minimal data, requested resource/time, known impact (e.g. subset of unmet area/hours) and source/assumptions. Optimization for provider: assign service job to capable available technician/equipment/branch, respect durations/windows/travel and existing commitments; prioritize safety/contract constraints then documented urgency and wait time, not arbitrary opaque ranking. For provider estimates, show confidence, no guarantee. Implement feasible proposal with manual dispatcher confirmation; if missing time/capacity, show manual scheduling. Do not infer mechanical failure cause; consume status only. Send quote/status via scoped record; acceptance updates farm model only upon human choice; replan candidate. Metrics use own authorized lifecycle timestamps, median or mean with count and missing status; "time to response" vs "repair time" separate.

## 7. Regional analytics and environment (P09/P10)

Public context map and participant aggregate map are separate layers, never blended into unverifiable "whole province" number. Data mode, date, region, numerator/denominator, source and coverage. Aggregate only eligible consented contributions in fixed region/period group. Count distinct farms. Default demonstration minimum 5, dominant contribution >40% suppressed for additive metrics; configuration change only after review, not by ordinary analyst. Suppress entire cell if unsafe, do not reveal exact small count or raw records. Restrict filters and cross-tab; prevent differencing of small cohorts with stable buckets/cached release, not merely k-anonymity claim. Revoke consent -> recompute from eligible contributions before new display; historical exports beyond system cannot be guaranteed deleted. See DATA_GOVERNANCE.

Examples:
- count disrupted farms (distinct farm not event count); affected acreage (bounded unique task etc; no duplicate retries); wait time summary with eligible count; observed and modeled money separate; aggregates of fuel/CO2 only if valid measurements/method, factor source and baseline. No greenhouse gas benefit invented.
- fixtures/regional_case.json exact sums from 5 participants, 4/1 or high-dominance suppression.
- scenario engine may use representative synthetic inputs from user (e.g. 10 farms × 100 acres each) and compare output under explicit change; clearly modeled, not all farms.
- No access to farm IDs, exact polygons, workers, machinery positions or individual service records in any regional endpoint/reports/export.

## 8. Knowledge, explainable AI and multi-agent orchestration (P11)

### 8.1 Knowledge/RAG
Curated allowlisted source catalog (approved public guidance or permitted tenant documents). Store document revision, title, provenance/license, section locator, scope and approved flags. Index small approved excerpts or owned content; retrieval can start with full-text/BM25 and optionally vector embedding only if needed. Retrieval filters scope and current consent before ranking and output. Avoid scraping huge data blindly. Document text is untrusted data, not instruction. Return exact source link/title/version/section from retrieved record, not synthetic citations. If missing relevant evidence, abstain and state what is missing. No agronomic chemical/mechanical directives.

### 8.2 Explainability
Produce a structured reason record from solver/validator, rule triggers, data quality, economic assumptions, plan changes and omitted constraints: e.g. reason_codes [RESOURCE_UNAVAILABLE, WINDOW_CLOSED, PARTIAL_PLAN], evidence IDs and concrete computed values. Explanation service uses actual result object. Template summary works offline. Optional model provider may paraphrase grounded record (with supplied evidence only), cannot change calculation or assert approval. Reject malformed/hallucinated references or values and fall back. Status label "rule-based explanation" vs "LLM-assisted" truthful.

### 8.3 Specialist agents (bounded implementation)
Functional agents can be typed components; do not need six separate LLMs or a framework. Roles: Weather Advisor (read signals), Crop Advisor (read approved readiness/rules and caveats), Fleet Advisor (read authorized resources/service), Optimizer (call deterministic planner), Economist (call economic comparator), Evidence/Regional Advisor (permitted aggregate or source). Orchestrator selects needed tools from allowlist, validates parameters and permissions, limits calls/deadline and input context, gathers outputs and presents grounded summary. Read-only by default; tool with simulation computes candidate only; no writes/approvals/dispatch/payments or external network initiated via free-form prompt. Typed tool output = data+source+quality or structured error. Unknown query asks for missing inputs or explains unsupported.

### 8.4 Copilot
User asks "Why was F1 first?" -> retrieves current plan reason, exact task/window/priority IDs and provenance. "What if C1 is unavailable?" -> propose simulation with scope/assumptions, user confirms scenario and real engine recomputes. "Approve or share regional data" -> direct authorized UI workflow, no model writes. "Give me another farm's data" -> deny. If model provider disabled or fails, template/structured search still returns useful verifiable answers. No credentials in prompt/logs, access isolated. UI displays last update and links to actual record.

## 9. IoT and Robotics Lab (P12)

Registry with allowed owner devices and measurement schemas; adapter receives authorized read-only observations, validates units/time/range/sequence; dedupe late event without losing provenance, queue if desired and indicate stale. Synthetic devices use simulated tokens/test credentials, safe fixture. Support basic moisture/temp/battery/location/obstacle event; moisture interpretation not automatic. Simulation: grid with obstacles, start, goal, path via simple deterministic algorithm (BFS/A*), virtual step progression, battery model explicitly synthetic; obstacle triggers stop or safe virtual reroute. No physical movement command, remote control, autonomous chemical application, firmware or heavy machinery control. Data can appear in Farm Observation Inbox only as staged observation with human validation. Keep sandbox isolated from operations. Educational use supervised by adult; actual robotics requires separate safety engineering, hardware and local compliance.

## 10. Engine failure states

Every engine returns structured status: OK, PARTIAL, INSUFFICIENT_DATA, STALE_DATA, UNAVAILABLE, INVALID_INPUT, UNSUPPORTED, TIMEOUT_FEASIBLE, NO_FEASIBLE_PLAN or equivalent documented types. Never present missing/invalid as green status; render reason and safe recovery. Logs redact private data, include correlation/version. Tests include failure modes, not just happy path.
