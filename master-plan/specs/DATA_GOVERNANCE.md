# Data sources, permissions, risk boundaries

## 1. Public and private source registry

The earlier strategic research identified the following candidate official/public or consented sources. Verify current licensing, actual endpoint/schema and access before implementing network adapters. This document does not grant access or guarantee production availability. Always ship local synthetic fixtures with attribution "AgentCraft synthetic demo" and a separate source mode. Store no personal data in fixtures.

| Source | Intended use | Limitations |
|---|---|---|
| ECCC MSC GeoMet: https://www.canada.ca/en/environment-climate-change/services/weather-general-tools-resources/weather-tools-specialized-data/msc-geomet-api-geospatial-web-services.html | Authorized/public weather forecasts and geodata | Time/location/resolution, source expiry; actual request/response to be verified, no invented API paths |
| Historical climate: https://climate.weather.gc.ca/ | Observed historical stations | Observations aren't archived forecasts issued at decision time |
| AAFC crop inventory: https://open.canada.ca/data/en/dataset/89073037-d2fc-4a6d-9ce9-f0b1bcb48745 | Annual historical crop maps | Not field ownership or current readiness; projections/coverage verify |
| AAFC satellite soil moisture: https://agriculture.canada.ca/en/agricultural-production/weather/satellite-soil-moisture | Regional context | Not direct grain moisture or field accessibility |
| SK crop reports: https://www.saskatchewan.ca/business/agriculture-natural-resources-and-industry/agribusiness-farmers-and-ranchers/market-and-trade-statistics/crops-statistics/crop-report | Public regional conditions/progress | Date/coverage only, not individual operations |
| SK planning guide: https://www.saskatchewan.ca/business/agriculture-natural-resources-and-industry/agribusiness-farmers-and-ranchers/farm-business-management/crop-planning-guide-and-crop-planner | Cost assumptions when allowed | General reference, not client prices or guarantee |
| Canada open government portal: https://open.canada.ca/ | Licensed public region geometry candidates | Verify geographic units/attribution; local demo geometry not official |
| Deere developer portal: https://developer.deere.com/precision/get-started | Future authorized read-only OEM adapter | Approval/consent/licensing required; no bypass, no assumption of credentials |
| AEF ISOBUS: https://www.aef-online.org/about-us/isobus.html | Future interoperability reference | Not automatic compatibility/permission |
| Farm/provider supplied CSV/GeoJSON/observations | Private decision support | Scope/permission, schema validation; no blanket publishing/training |
| Robotics sandbox fixture | Educational telemetry | Synthetic, no physical control |

Prioritize real import functionality and synthetic adapter tests. P03/P09 implement provider protocol plus at least one optional practical authorized public data ingest (could be validated manual downloaded CSV/GeoJSON with provenance instead of live network). If online access unavailable, report limitation and use clearly tagged fixtures; no scraped/bypassed access. Never automatically present a fixture as live. External adapters disabled by default. No live OEM or robotics provider required for final demo.

## 2. Consent and data flow

- Default owner-only. Every shared record has purpose, recipient/scope, minimum fields, effective/expiry, version and revocation. Display what will be shared, with whom and why, require actual affirmative action. No preselected consent checkbox for unrelated sharing.
- Farm can operate without sharing with industry/region/training. Separate permissions for service, aggregate research and training; decline must not cripple base farm function.
- Recipient access via scoped sanitized projection, not private raw query. Revoke/expire blocks new reads/actions, cache invalidation, and future aggregation; record audit. Preserve own/history as legally/contractually justified; document limits for already exported data. Demo does not claim compliance certification.
- Industry may expose own resource capacity or offer estimates by controlled scope. Farm sees only provider responses to own requests and intentionally published catalogue.
- Regional aggregation: group by fixed configured coarse region and period/metric, distinct opted-in farm orgs; demo k=5, max additive contributor >40% suppression. No fine filters or individual drilldown; small/dominant cohorts withheld. Avoid differencing repeated exports with stable publication/suppression rules; revision number and review before public sharing. Separate demo/public from consented data; never reclassify synthetic as official. No raw farm IDs or granular coordinates in regional payload/log/export. Threshold is demonstration safeguard, not mathematical anonymity guarantee or production privacy clearance. Further privacy impact review necessary before real release.
- Model training: never use private content by default, needs separate specific grant, data processing terms and secure storage. Retrieval respects document/tenant scope. Data minimization; no full private dataset passed to external LLM by default.
- Role and tenant controls enforced server-side; UI visibility only supplementary. Platform admin cannot read private records merely by selecting an org; support metadata limited and audit.
- PIPEDA guidance for cross-border commercial personal information: https://www.priv.gc.ca/en/privacy-topics/privacy-laws-in-canada/the-personal-information-protection-and-electronic-documents-act-pipeda/pipeda_brief/ — actual applicable legal duties, data hosting, retention, privacy and liability require qualified review before handling real participant data. Respect specific First Nations/Métis community governance and consent if invited; no blanket assumption.

## 3. Safety/reliability limits

Human approves plans and service actions; automated recommendation not actual machine control or booking. Safety rules and equipment manufacturer limitations have precedence; unknown or unvalidated conditions block execution-ready status. Demo is not professional agronomy or mechanical service advice; no pesticides, dosage, remote actuation, worker tracking or unverified predictive diagnosis. For actual deployments require qualified agronomy/engineering, test protocol, contracts and independent safety review. Educational robotics only under adult supervision; simulator not controller. Handle data loss/invalid inputs, timeouts and low confidence with explicit state; no "AI says safe" claim.

## 4. Security baseline (not giant compliance framework)

Authentication with appropriate password hashing/session/token management; authorization at domain/API level; org-scoped queries; parameterized queries, validation and payload limits; secure defaults, environment variables and example config without secrets; rate limiting/session expiry as warranted; HTTPS for nonlocal; secure cookies/CSRF for cookie auth or equivalent; audit redaction, backup/restore and dependency review. Demo endpoints restricted and disabled in production. Avoid leaking tokens via UI/local cache/log. Test cross-tenant/role denial and direct object access, revoked consent, upload invalid input, prompt injection, expired/duplicate offers, telemetry token scope. No claim of audited compliance or production safety.
