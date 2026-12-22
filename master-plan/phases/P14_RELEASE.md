# P14 — Release, operability and controlled pilot readiness
Prerequisite P13 APPROVED. Read specs/ARCHITECTURE.md; specs/QA.md; specs/DATA_GOVERNANCE.md; templates/PILOT_EVIDENCE.md.
## Implementation
1. Finalize reproducible build, configuration/environment matrix, migrations, isolated demo lifecycle, deployment instructions for one supported hosting/local topology. Pin runtime/dependencies. Configure secrets, HTTPS/reverse proxy guidance, health/ready, logs, request IDs, safe resource/time limits and backup schedule. No default public demo credentials or actual external deployment without owner instruction.
2. Implement/test backup and restore (DB + required files/metadata) to clean isolated target: show seeded decisions, audit/config/schema and checksums/counts; document recovery steps, migration rollback or snapshot recovery; test actual failed dependency and recovery. 
3. Write owner/operator runbook: start/stop, seed/reset, data management and privacy, source refresh, adapter troubleshooting, permission/consent, support/report issue, known performance and scaling limits. Make setup usable for another developer/reviewer. Include minimal pilot training guide.
4. Prepare pilot evidence checklist: consent/agreement, local collaborator, validated crop rules, representativeness and historical/time-correct data, baseline and shadow mode, independent evaluation and safety/incident handling. Mark not satisfied until real evidence; no immigration/funding/endorsement/verified savings claims. Distinguish demo release vs field deployment criteria.
5. Re-run full suite and fresh checkout restore, produce release notes, version tag recommendation, package instructions, consolidated completion matrix and open risks. Remove unused code/dependencies only with regression test; keep modular map and state accurate. 
## Deliverables
Deployable demo/pilot candidate, backup/restore evidence, operating instructions, release notes, feature/test trace and pilot gate.
## Acceptance
| ID | Check | Pass |
|---|---|---|
| P14-T01 | clean checkout build/start/migrate/seed documented | another setup reproducible; all portals and core engines function |
| P14-T02 | backup, restore to isolated DB and verify records | decisions/consents/observations persist, versions/record counts match; recovery documented |
| P14-T03 | stop dependency, inspect health/logs, restart | not-ready then recover; no sensitive payloads/secrets |
| P14-T04 | non-demo config verification | demo reset/personas disabled, restricted access; no public secrets |
| P14-T05 | full regression and acceptance matrix | no hidden failure, exact fixture and security gates pass or BLOCKED |
| P14-T06 | deliver field pilot checklist with actual unmet items | no unearned approval or claims; clear next steps separate from demo |
## Stop
No launch beyond owner's authorized environment. Report final demo release status and unmet field pilot/validation requirements; owner approves release. Do not silently declare real-world readiness.
