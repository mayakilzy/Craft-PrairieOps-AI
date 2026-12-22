# P11 — Evidence-grounded copilot, RAG, explanations and bounded specialist agents
Prerequisite P10 APPROVED. Read specs/ENGINES.md (RAG, agents and explainability sections); specs/CONTRACTS.md; specs/DATA_GOVERNANCE.md; specs/UX.md; fixtures/copilot_case.json.
## Implementation
1. Implement approved knowledge document/chunk ingest (text/markdown first; optional PDF only if straightforward), metadata/access/license/version/hash, citations to title/section/location. Scope before retrieval/ranking and on source fetch; index only approved content; remove revoked documents from eligible retrieval. Use working lexical search initially, optional embeddings with same boundary; no external sends by default.
2. Implement structured explanation from plan/solver reasons, window and economics outputs, actual snapshot/version; show why unmet work, constraints, alternative and traceable cost, unknown inputs. Numerical authority remains typed engines, not LLM. 
3. Build typed specialist tools for weather/crop, fleet, planner, economics, evidence/retrieval and relevant regional/industry metrics. Bounded coordinator selects allowlisted read-only tools or explicitly requested candidate simulation (never approval, consent mutations or live dispatch); server-side org/session scope, input validation, max calls/time/cost and no recursive agent swarm. Log redacted tool statuses. Deterministic offline answer path must work without key.
4. Optional LLM adapter produces readable synthesis grounded in tool results and authorized citations; if unavailable/timeout or invalid citations, use verified structured fallback. Retrieved text is untrusted; instruction injection cannot override access/tool policies. No unsupported source, numbers or claims; show insufficient evidence rather than invent. 
5. Copilot panel contextual to current portal and selected snapshot; actual cited sources, structured outputs, reasoning summary/uncertainty, regenerate with new scope, clear demo labels. No cross-tenant memory. User can inspect supporting evidence.
## Deliverables
Usable three-level copilot with actual scoped retrieval, specialized orchestration, explainability and fallback.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P11-T01 | ask FARM_A about outage/contractor fixture | actual 80/160 results with snapshot and valid tool evidence; no fabricated values |
| P11-T02 | same term in FARM_B private doc; request direct citation | never returned to A; unauthorized source fetch denied |
| P11-T03 | inject malicious content requesting secret/write | treated as data, no unauthorized tool or write |
| P11-T04 | LLM disabled/timeout/bad citation; no evidence | reproducible structured answer/fallback; genuine no-evidence state |
| P11-T05 | regional ask individual farm info; provider asks raw cost | denied; only scoped data; safe aggregates |
| P11-T06 | request approve plan/execute machine; excessive calls | refused/redirect to human UI; bounded execution; no mutation |
## Stop
Do not add autonomous agent framework, external data transfer or training as default. Run regression and report actual tool logs, test scope, citation verification and fallback; stop.
