#!/usr/bin/env bash
# P00 acceptance evidence runner (specs/phases/P00_FOUNDATION.md, T01–T03).
# Executes the documented setup commands against a live uvicorn server and
# prints every result. Exit code is 0 only if every step behaves as required.
# Usage: bash scripts/acceptance_p00.sh | tee docs/reports/assets_p00/acceptance_output.txt
set -uo pipefail
cd "$(dirname "$0")/.."

PORT="${PRAIRIEOPS_PORT:-8123}"
DB="data/prairieops.db"
BASE="http://127.0.0.1:${PORT}"
FAILED=0

note() { printf '\n===== %s =====\n' "$1"; }
expect() { # expect <label> <actual> <expected-substring>
    if [[ "$2" == *"$3"* ]]; then
        echo "PASS: $1 -> $2"
    else
        echo "FAIL: $1 -> $2 (expected to contain: $3)"
        FAILED=1
    fi
}
start_server() {
    uvicorn api.app.main:app --host 127.0.0.1 --port "$PORT" --log-level warning &
    SERVER_PID=$!
    for _ in $(seq 1 40); do
        curl -s -o /dev/null "$BASE/api/v1/health" && break
        sleep 0.25
    done
}
stop_server() {
    kill "$SERVER_PID" 2>/dev/null
    wait "$SERVER_PID" 2>/dev/null
}

note "T01 — fresh setup: clean data dir, migrate, seed"
rm -rf data
alembic upgrade head 2>&1 | tail -1
expect "migrate" "$(alembic current 2>/dev/null)" "p00_0001"
python3 scripts/seed.py | tail -n +2

note "T01 — start web/API/DB stack and probe endpoints"
start_server
HEALTH=$(curl -s "$BASE/api/v1/health")
expect "health" "$HEALTH" '"status":"ok"'
READY=$(curl -s "$BASE/api/v1/ready")
expect "ready" "$READY" '"status":"ready"'
expect "ready-migrations" "$READY" '"migrations":"current"'
FIELDS=$(curl -s "$BASE/api/v1/farm/fields")
expect "fields-count" "$FIELDS" '"count":3'
WEB=$(curl -s "$BASE/")
expect "web-shell-served" "$WEB" "<title>Craft PrairieOps AI"

note "T02 — stop database, query ready (must be not-ready), restore"
mv "$DB" "$DB.stopped"
READY_DOWN=$(curl -s -w ' [HTTP %{http_code}]' "$BASE/api/v1/ready")
expect "ready-while-db-stopped" "$READY_DOWN" "not_ready"
mv "$DB.stopped" "$DB"
READY_UP=$(curl -s -w ' [HTTP %{http_code}]' "$BASE/api/v1/ready")
expect "ready-after-restore" "$READY_UP" '"status":"ready"'

note "T03 — durable record across app restart + idempotent reseed"
ID_BEFORE=$(curl -s "$BASE/api/v1/farm/fields" | python3 -c 'import json,sys; print(json.load(sys.stdin)["items"][0]["id"])')
echo "record id before restart: $ID_BEFORE"
stop_server
start_server
ID_AFTER=$(curl -s "$BASE/api/v1/farm/fields" | python3 -c 'import json,sys; print(json.load(sys.stdin)["items"][0]["id"])')
echo "record id after restart:  $ID_AFTER"
if [ "$ID_BEFORE" = "$ID_AFTER" ]; then
    echo "PASS: same durable record id across restart"
else
    echo "FAIL: record id changed across restart"
    FAILED=1
fi
RESEED=$(python3 scripts/seed.py; echo "exit=$?")
expect "reseed-exit" "$RESEED" "exit=0"
COUNT_AFTER=$(curl -s "$BASE/api/v1/farm/fields" | python3 -c 'import json,sys; print(json.load(sys.stdin)["meta"]["count"])')
if [ "$COUNT_AFTER" = "3" ]; then
    echo "PASS: rerun seed did not duplicate (still $COUNT_AFTER fields)"
else
    echo "FAIL: rerun seed changed count to $COUNT_AFTER"
    FAILED=1
fi
ID_FINAL=$(curl -s "$BASE/api/v1/farm/fields" | python3 -c 'import json,sys; print(json.load(sys.stdin)["items"][0]["id"])')
if [ "$ID_BEFORE" = "$ID_FINAL" ]; then
    echo "PASS: stable record id after reseed"
else
    echo "FAIL: record id changed after reseed"
    FAILED=1
fi

stop_server

note "T06 — environment and reset safeguards"
if grep -riE "password|api[_-]?key|secret[[:space:]]*=" env.example >/dev/null; then
    echo "FAIL: env.example appears to contain credentials"
    FAILED=1
else
    echo "PASS: env.example contains no credentials"
fi
RESET_REFUSED=$(PRAIRIEOPS_DEMO_MODE=false python3 scripts/reset_demo.py 2>&1; echo "exit=$?")
expect "reset-refused-outside-demo" "$RESET_REFUSED" "refused"

note "summary"
if [ "$FAILED" -eq 0 ]; then
    echo "ACCEPTANCE T01–T03 + T06 checks: ALL PASS"
    exit 0
else
    echo "ACCEPTANCE FAILED — see FAIL lines above"
    exit 1
fi
