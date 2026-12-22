# P09 — Regional public intelligence baseline
Prerequisite P08 APPROVED. Read specs/PRODUCT.md regional; specs/ENGINES.md §§1–2; specs/DATA_GOVERNANCE.md; specs/UX.md; specs/CONTRACTS.md.
## Implementation
1. Add versioned regions (six configured Saskatchewan-oriented demo regions or approved public boundaries with explicit taxonomy/version). Do not fabricate official boundaries; synthetic polygons labeled illustrative. Region membership coarse; public data at actual source resolution.
2. Dataset registry and ingestion interface for weather/production/crop/area or other useful official datasets when license/schema/access verified; use public file upload or documented adapter, no API/key required by default. Store source/version/URL or fixture ref, license/attribution, coverage, timestamps, unit, quality, last retrieval error. Validate and reject incompatible schema/units. Never quietly switch public to synthetic.
3. Create regional map/filter/time selection, data availability/freshness, baseline cards/chart and source details. Display missing/no coverage, don't fabricate county/field inference or province totals. Accessible alternative table and export metadata.
4. Add reproducible synthetic regional baseline fixture or generated deterministic labeled records. Regional portal reads public/demo only in this phase; raw farm/provider data denied. 
## Deliverables
Configured region view, usable registry/ingestion, public/synthetic baseline, provenance and exports.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P09-T01 | load configured regions + baseline; filter region/time | geometry and values match supplied records; labels show illustrative or actual source |
| P09-T02 | malformed file/unknown units/no license or source details | reject or quarantine; no silent metric |
| P09-T03 | stale/unavailable adapter | last known timestamps and coverage; no fresh/fake data |
| P09-T04 | export filtered table | units, source, period and origin intact |
| P09-T05 | regional user direct farm/provider ID queries | unauthorized; receives public/demo baseline only |
## Stop
No official government data integration claim unless tested and sourced. Run earlier regressions; list sources actually used, known coverage/gaps; report and stop.
