# Standing instructions — Craft PrairieOps AI application repository

This is the **authoritative application source repository**. The product
specification (Master Plan v1.0) is preserved unchanged under `master-plan/`
— read it there, never edit it. Implementation runbook: `README.md`;
navigation: `MODULE_MAP.md`; live state: `PROJECT_STATE.md` + `PROGRESS.json`.

## Build protocol (every phase P01–P14)

1. Start from the latest **approved** `main`; create a dedicated phase branch
   `pNN-<name>` for the active phase.
2. Read the active phase file under `master-plan/phases/` plus the spec
   sections it references; implement exactly that scope (no premature phases).
3. Run `python scripts/verify_phase.py <PNN>` and the phase acceptance
   checks; everything green, nonzero exit on failure, real evidence only.
4. Update `PROJECT_STATE.md`, `PROGRESS.json` and `MODULE_MAP.md` (compact).
5. Commit with coherent history (no force-push) and push the phase branch to
   `https://github.com/mayakilzy/Craft-PrairieOps-AI.git`.
6. Upload the phase report, actual test logs and screenshots into the
   documentation repository `mayakilzy/repo-info` under
   `Craft-PrairieOps-AI/<PNN>/` (screenshots in a `screenshots/` subfolder),
   including the exact tested application commit SHA and commit URL.
7. Verify remotely (`git ls-remote`, fresh clone check) that the pushed
   commits and uploaded files exist.
8. **Stop and await the owner's explicit approval.** Merge the phase into
   `main` only after approval. If corrections are needed, keep the same
   phase branch, publish the updated implementation and evidence again.

## Security and repository hygiene

- Credentials are provided securely and live only in the local secure store
  outside git (`.secure/`, ignored). Never put tokens, secrets, passwords,
  `.env`, local databases (`data/`), `node_modules/`, virtual environments,
  caches or generated build artifacts into commits, remote URLs, logs,
  screenshots or reports.
- Never use force-push as a routine operation; never modify unrelated
  repositories or projects; never change repository settings or bypass
  branch protection.
- The latest approved application state must always be recoverable from
  GitHub so development can continue in a new session or with a different
  implementation model.

## Standing implementation rules (summary — full text in master-plan/AGENTS.md)

- One phase at a time; smallest complete vertical slice; no fake success,
  placeholder analytics, invented test outputs or hard-coded results.
- Honest states: SYNTHETIC / PUBLIC / CONSENTED / DERIVED data always
  labeled; unavailable features accurately labeled.
- Tests exercise real code paths; offline by default; preserve prior
  acceptance behavior; update the module map and compact state after each
  phase; phase reports use `master-plan/templates/PHASE_REPORT.md`.
