#!/usr/bin/env bash
# Craft PrairieOps AI — start the application (API + built web shell).
# Requires: scripts/setup.sh completed once (deps installed, DB migrated+seeded).
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d web/dist ]; then
  echo "web/dist not found — building web shell (one-time)..."
  (cd web && npm ci && npm run build)
fi

echo "Starting Craft PrairieOps AI on http://127.0.0.1:8000 (API docs: /docs)"
exec uvicorn api.app.main:app --host "${PRAIRIEOPS_HOST:-127.0.0.1}" --port "${PRAIRIEOPS_PORT:-8000}"
