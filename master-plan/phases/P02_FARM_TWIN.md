# P02 — Farm digital twin and geospatial foundation
Prerequisite P01 APPROVED. Read specs/PRODUCT.md farm; specs/ENGINES.md §1; specs/CONTRACTS.md §§1–2,4–6; specs/UX.md farm; data governance.
## Implementation
1. Migrate farm profiles/seasons, fields, crop code/readiness, machines/capabilities/rates, operators/shifts/limits, availability, storage/transport and work tasks. Typed units and nonnegative constraints; stable ID, state/provenance and scope. Store timestamps in UTC; local display in chosen IANA time zone. Guard deletions/history.
2. Create map view, season and field list/detail, summary of acreage and assets. Validate Polygon/MultiPolygon CRS/geometry, derive area correctly; retain user declared and computed acreage and warn on discrepancy. Use local vectors if basemap unavailable; region scope coarse. Flag overlapping active same-season fields.
3. Build CSV import for tabular records and GeoJSON field import: document examples/schema and units, parse/validate preview without writes, specify rows/errors, allow confirmation of valid rows (atomic chosen batch or clear per-row result); detect repeat source, duplicate identifiers and conflicts. No silent repair; reject dangerous/unbounded input.
4. CRUD UI and API for task, equipment, operator and availability; explicit slots, remaining area, status; no negative area or over-completion. Unavailable/incomplete resource is labeled, not silently assumed. Add authorized CSV/GeoJSON exports with source/units.
5. Seed synthetic shapes and roles; real map display, traceability and data freshness. Emit domain change events for later planner without cross-org data.
## Deliverables
Working Farm Twin data, import preview/commit, map, resource/work inventory, validation/export and tests.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P02-T01 | CRUD season, field, resource/task and reload | persisted scoped values; work/area units round trip |
| P02-T02 | import valid synthetic GeoJSON/CSV preview then commit and retry | preview writes zero; valid commit once; duplicate recognized |
| P02-T03 | invalid/self-intersecting polygon, invalid CRS, negative acreage/rate, end before start | field-specific rejection; state intact |
| P02-T04 | valid field with declared vs calculated area > configured tolerance | warning + review; both values shown; computed area not degrees squared |
| P02-T05 | offline basemap, overlap within active season, different season | geometry/text available; warning only where relevant; no double count |
| P02-T06 | farm B imports/exports farm A ID | denied; audit and no data leak |
## Stop
Do not build satellite crop classification or actual surveying/telemetry. Run P00–P01 regressions plus task/resource tests; report and stop.
