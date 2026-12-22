#!/usr/bin/env bash
# Craft PrairieOps AI — one-time local setup (documented in README.md).
# Installs pinned backend dependencies, tooling and the web application build.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> Backend: installing pinned dependencies"
python3 -m pip install -r api/requirements-dev.txt

echo "==> Backend: applying database migrations"
alembic upgrade head

echo "==> Backend: seeding isolated demo data (idempotent)"
python3 scripts/seed.py

echo "==> Web: installing pinned frontend dependencies"
cd web && npm ci

echo "Setup complete. Start the stack with: bash scripts/dev.sh"
