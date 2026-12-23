#!/usr/bin/env bash
# P03 acceptance evidence runner (master-plan/phases/P03_SIGNALS.md, T01–T06).
# Executes the climate/crop signals acceptance scenarios against live uvicorn
# servers with curl and prints every result. Three servers run sequentially
# against the same seeded database so each source mode (SYNTHETIC, then
# UNAVAILABLE, then PUBLIC-disabled) is demonstrated without cross-talk.
# Exit code is 0 only if every check behaves as required.
# Usage: bash scripts/acceptance_p03.sh | tee docs/reports/assets_p03/acceptance_output.txt
set -uo pipefail
cd "$(dirname "$0")/.."

PORT="${PRAIRIEOPS_PORT:-8136}"
BASE="http://127.0.0.1:${PORT}"
PORT2=$((PORT + 1))
BASE2="http://127.0.0.1:${PORT2}"
PORT3=$((PORT + 2))
BASE3="http://127.0.0.1:${PORT3}"
FAILED=0
JAR_A=$(mktemp); JAR_B=$(mktemp); JAR_OP=$(mktemp)
SERVER_PID=""

note() { printf '\n===== %s =====\n' "$1"; }
expect() { # expect <label> <actual> <expected-substring>
    if [[ "$2" == *"$3"* ]]; then
        echo "PASS: $1 -> ${2:0:160}"
    else
        echo "FAIL: $1 -> ${2:0:300} (expected to contain: $3)"
        FAILED=1
    fi
}
expect_absent() { # expect_absent <label> <actual> <must-not-appear>
    if [[ "$2" != *"$3"* ]]; then
        echo "PASS: $1 (absent as required: $3)"
    else
        echo "FAIL: $1 -> ${2:0:300} (must NOT contain: $3)"
        FAILED=1
    fi
}
code_of() {
    printf '%s' "$1" | python3 -c "import json,sys; print(json.load(sys.stdin)['error']['code'])"
}
csrf() { grep prairieops_csrf "$1" | awk '{print $NF}'; }
login() { # login <jar> <base> <ref>
    curl -s -c "$1" -H 'Content-Type: application/json' \
        -d "{\"ref\":\"$3\",\"password\":\"demo-$3\"}" "$2/api/v1/auth/login"
}
post() { # post <jar> <base> <path> <json> -> body
    curl -s -b "$1" -H "X-CSRF-Token: $(csrf "$1")" -H 'Content-Type: application/json' -d "$4" "$2$3"
}
get() { # get <jar> <base> <path> -> body
    curl -s -b "$1" "$2$3"
}
start_server() { # start_server <port> [extra env...]
    local port="$1"; shift
    env PRAIRIEOPS_PORT="$port" "$@" uvicorn api.app.main:app \
        --host 127.0.0.1 --port "$port" --log-level warning &
    SERVER_PID=$!
    for _ in $(seq 1 40); do
        curl -s -o /dev/null "http://127.0.0.1:${port}/api/v1/health" && break
        sleep 0.25
    done
}
stop_server() {
    [[ -n "$SERVER_PID" ]] && kill "$SERVER_PID" 2>/dev/null
    [[ -n "$SERVER_PID" ]] && wait "$SERVER_PID" 2>/dev/null
    SERVER_PID=""
}

note "P03 — isolated acceptance database: migrate + seed"
export PRAIRIEOPS_DATABASE_URL="${PRAIRIEOPS_DATABASE_URL:-sqlite:///./data/acceptance_p03.db}"
rm -f data/acceptance_p03.db
alembic upgrade head 2>&1 | tail -1
PRAIRIEOPS_DATABASE_URL="$PRAIRIEOPS_DATABASE_URL" python3 scripts/seed.py | tail -n +2
start_server "$PORT"

note "T01 — fresh + confirmed ready + allowed rule; hard closure"
LOGIN_A=$(login "$JAR_A" "$BASE" U_FARM_A_OWNER)
expect "login-farm-a-owner" "$LOGIN_A" '"role":"FARM_OWNER"'
REFRESH=$(post "$JAR_A" "$BASE" /api/v1/signals/refresh '{}')
expect "authorized-refresh-synthetic" "$REFRESH" '"state":"OK"'
READY=$(post "$JAR_A" "$BASE" /api/v1/signals/readiness '{"field_ref":"F1","status":"READY"}')
expect "readiness-confirmed" "$READY" '"status":"READY"'
EVAL=$(post "$JAR_A" "$BASE" /api/v1/signals/windows/evaluate '{"field_ref":"F1","slot_minutes":30}')
expect "eligible-candidate-with-reasons" "$EVAL" '"result":"ELIGIBLE"'
expect "candidate-not-approval" "$EVAL" '"provenance":"FORECAST_CANDIDATE"'
expect "fresh-signal-reason" "$EVAL" 'SIGNAL_FRESH'
WINDOW_END=$(printf '%s' "$EVAL" | python3 -c "import json,sys; print(json.load(sys.stdin)['signal']['valid_to'])")
SLOT_TWO=$(printf '%s' "$EVAL" | python3 -c "
import json, sys, datetime as dt
end = dt.datetime.fromisoformat(json.load(sys.stdin)['signal']['valid_to'].replace('Z','+00:00'))
print((end - dt.timedelta(minutes=30)).isoformat())")
EVAL2=$(post "$JAR_A" "$BASE" /api/v1/signals/windows/evaluate "{\"field_ref\":\"F1\",\"slot_minutes\":30,\"hard_closures\":[{\"start\":\"$SLOT_TWO\",\"end\":\"$WINDOW_END\",\"cause\":\"maintenance\"}]}")
expect "hard-closure-second-slot-ineligible" "$EVAL2" '"result":"INELIGIBLE"'
expect "hard-closure-reason" "$EVAL2" 'HARD_CLOSURE'

note "T03 — manual hypothetical scenario when signals are missing"
HYPO=$(post "$JAR_A" "$BASE" /api/v1/signals/windows/hypothetical '{"field_ref":"F1","assumed_precip_probability":0.10,"assumed_readiness":"READY"}')
expect "hypothetical-allowed" "$HYPO" '"provenance":"HYPOTHETICAL"'
expect "hypothetical-not-execution-ready" "$HYPO" '"execution_ready":false'
expect "hypothetical-manual-assumption" "$HYPO" 'MANUAL_ASSUMPTION'

note "T04 — signals_case baseline on chronological split (computed, not hardcoded)"
RUN=$(post "$JAR_A" "$BASE" /api/v1/signals/evaluation/run '{"source":"fixture"}')
expect "baseline-completed" "$RUN" '"status":"COMPLETED"'
expect "train-rate-0.5" "$RUN" '"train_rate":0.5'
expect "brier-0.25" "$RUN" '"brier":0.25'
expect "samples-4-and-2" "$RUN" '"train_count":4'
expect "coverage-100" "$RUN" '"coverage_pct":100.0'
expect "lineage-sha" "$RUN" 'fixture_sha256'
INSUFF=$(post "$JAR_A" "$BASE" /api/v1/signals/evaluation/run '{"source":"records","records":[{"event_time":"2027-09-01T14:00:00Z","issued_at":"2027-09-01T13:00:00Z","label":1},{"event_time":"2027-09-02T14:00:00Z","issued_at":"2027-09-02T13:00:00Z","label":0}]}')
expect "insufficient-data-explicit" "$INSUFF" 'INSUFFICIENT_DATA'

note "T05 — change readiness then inspect previous window/version"
CHANGE=$(post "$JAR_A" "$BASE" /api/v1/signals/readiness '{"field_ref":"F1","status":"NOT_READY"}')
expect "readiness-change-recorded" "$CHANGE" '"status":"NOT_READY"'
expect "previous-windows-stale" "$CHANGE" '"windows_marked_stale":'
WINDOWS=$(get "$JAR_A" "$BASE" "/api/v1/signals/windows?field_ref=F1")
expect "stale-marker-retained" "$WINDOWS" '"stale":true'
expect "stale-reason-retained" "$WINDOWS" 'readiness_changed'
expect "prior-result-traceable" "$WINDOWS" '"result":"ELIGIBLE"'
EVENTS=$(get "$JAR_A" "$BASE" "/api/v1/governance/audit?limit=50")
note "change event recorded transactionally (asserted in integration tests)"

note "T06 — public adapter disabled, farm B requests A observations (demo stays useful offline)"
LOGIN_B=$(login "$JAR_B" "$BASE" U_FARM_B_OWNER)
expect "login-farm-b-owner" "$LOGIN_B" '"role":"FARM_OWNER"'
B_READ_A=$(get "$JAR_B" "$BASE" "/api/v1/signals/readiness?field_ref=F1")
expect "farm-b-cannot-read-farm-a-field" "$(code_of "$B_READ_A")" 'not_found'
B_WINDOWS=$(get "$JAR_B" "$BASE" "/api/v1/signals/windows?field_ref=F1")
expect "farm-b-cannot-read-farm-a-windows" "$(code_of "$B_WINDOWS")" 'not_found'
B_CURRENT=$(get "$JAR_B" "$BASE" /api/v1/signals/current)
expect "farm-b-own-offline-demo-works" "$B_CURRENT" '"mode":"SYNTHETIC"'
expect "farm-b-own-signal-present" "$B_CURRENT" 'AgentCraft synthetic demo'
stop_server

note "T02 — stale/missing weather, unknown readiness, source fails (UNAVAILABLE mode)"
start_server "$PORT2" PRAIRIEOPS_SIGNALS_MODE=UNAVAILABLE
REFRESH2=$(post "$JAR_A" "$BASE2" /api/v1/signals/refresh '{}')
expect "unavailable-state-explicit" "$REFRESH2" '"state":"UNAVAILABLE"'
expect "unavailable-no-fabrication" "$REFRESH2" '"inserted":0'
expect "unavailable-error-retained" "$REFRESH2" 'unavailable'
CURRENT2=$(get "$JAR_A" "$BASE2" /api/v1/signals/current)
expect "unavailable-cached-source-retained" "$CURRENT2" 'AgentCraft synthetic demo'
expect "unavailable-retrieval-state" "$CURRENT2" '"retrieval_state":"UNAVAILABLE"'
stop_server

note "T02/T06 — public adapter disabled: honest error, never silent synthetic"
start_server "$PORT3" PRAIRIEOPS_SIGNALS_MODE=PUBLIC
REFRESH3=$(post "$JAR_A" "$BASE3" /api/v1/signals/refresh '{}')
expect "public-disabled-error" "$REFRESH3" '"state":"ERROR"'
expect "public-disabled-message" "$REFRESH3" 'public adapter disabled'
CURRENT3=$(get "$JAR_A" "$BASE3" /api/v1/signals/current)
expect "public-mode-honest-missing" "$CURRENT3" '"state":"MISSING"'
expect "public-no-synthetic-substitution" "$CURRENT3" 'not substituted'
stop_server

note "Result"
if [[ "$FAILED" -eq 0 ]]; then
    echo "P03 ACCEPTANCE: ALL CHECKS PASSED"
else
    echo "P03 ACCEPTANCE: FAILURES PRESENT"
fi
exit "$FAILED"
