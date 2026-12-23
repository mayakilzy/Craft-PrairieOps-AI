#!/usr/bin/env bash
# P01 acceptance evidence runner (specs/phases/P01_GOVERNANCE.md, T01–T06).
# Executes the governance acceptance scenarios against a live uvicorn server
# with curl and prints every result. Exit code is 0 only if every check
# behaves as required (cross-tenant deny, consent lifecycle, versions,
# idempotency, audit, demo isolation).
# Usage: bash scripts/acceptance_p01.sh | tee docs/reports/assets_p01/acceptance_output.txt
set -uo pipefail
cd "$(dirname "$0")/.."

PORT="${PRAIRIEOPS_PORT:-8125}"
BASE="http://127.0.0.1:${PORT}"
FAILED=0
JAR_A=$(mktemp); JAR_P=$(mktemp); JAR_B=$(mktemp)

note() { printf '\n===== %s =====\n' "$1"; }
expect() { # expect <label> <actual> <expected-substring>
    if [[ "$2" == *"$3"* ]]; then
        echo "PASS: $1 -> ${2:0:160}"
    else
        echo "FAIL: $1 -> ${2:0:300} (expected to contain: $3)"
        FAILED=1
    fi
}
code_of() { # code_of <body> -> error.code field
    printf '%s' "$1" | python3 -c "import json,sys; print(json.load(sys.stdin)['error']['code'])" 2>/dev/null || echo "no-error-code"
}
csrf() { # csrf <jar> -> csrf cookie value
    grep prairieops_csrf "$1" | awk '{print $NF}'
}
login() { # login <jar> <ref>
    curl -s -c "$1" -H 'Content-Type: application/json' \
        -d "{\"ref\":\"$2\",\"password\":\"demo-$2\"}" "$BASE/api/v1/auth/login"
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
trap stop_server EXIT

note "P01 — isolated acceptance database: migrate + seed"
export PRAIRIEOPS_DATABASE_URL="${PRAIRIEOPS_DATABASE_URL:-sqlite:///./data/acceptance_p01.db}"
rm -f data/acceptance_p01.db
alembic upgrade head 2>&1 | tail -1
PRAIRIEOPS_DATABASE_URL="$PRAIRIEOPS_DATABASE_URL" python3 scripts/seed.py | tail -n +2
start_server

note "T01 — login as every persona type, unauthorized switch, logout"
LOGIN_A=$(login "$JAR_A" U_FARM_A_OWNER)
expect "login-farm-owner" "$LOGIN_A" '"role":"FARM_OWNER"'
LOGIN_P=$(login "$JAR_P" U_IND_A_DISPATCH)
expect "login-provider" "$LOGIN_P" '"org":{"ref":"IND_A"'
LOGIN_B=$(login "$JAR_B" U_FARM_B_OWNER)
expect "login-farm-b" "$LOGIN_B" '"org":{"ref":"FARM_B"'
BAD_LOGIN=$(curl -s -H 'Content-Type: application/json' -d '{"ref":"U_FARM_A_OWNER","password":"nope"}' "$BASE/api/v1/auth/login")
expect "login-wrong-password" "$BAD_LOGIN" 'invalid_credentials'
SWITCH_DENY=$(curl -s -b "$JAR_A" -c "$JAR_A" -H "X-CSRF-Token: $(csrf "$JAR_A")" -H 'Content-Type: application/json' -d '{"org_id":"FARM_B"}' "$BASE/api/v1/auth/switch-org")
expect "switch-to-non-member" "$SWITCH_DENY" 'forbidden'
CSRF_DENY=$(curl -s -b "$JAR_A" -H 'Content-Type: application/json' -d '{"org_id":"FARM_B"}' "$BASE/api/v1/auth/switch-org")
expect "mutation-without-csrf" "$CSRF_DENY" 'csrf_invalid'
curl -s -b "$JAR_A" -c "$JAR_A" -H "X-CSRF-Token: $(csrf "$JAR_A")" -X POST "$BASE/api/v1/auth/logout" > /dev/null
AFTER_LOGOUT=$(curl -s -b "$JAR_A" "$BASE/api/v1/farm/fields")
expect "session-invalid-after-logout" "$AFTER_LOGOUT" 'session_invalid'
login "$JAR_A" U_FARM_A_OWNER > /dev/null  # fresh session for later sections

note "T02 — cross-tenant deny (list, direct ID, export, raw twin)"
UNAUTH=$(curl -s "$BASE/api/v1/farm/fields")
expect "unauthenticated-list" "$UNAUTH" 'session_invalid'
FIELDS_A=$(curl -s -b "$JAR_A" "$BASE/api/v1/farm/fields")
expect "farm-a-sees-only-own" "$FIELDS_A" '"org_ref":"FARM_A","origin":"SYNTHETIC"'
CROSS_LIST=$(curl -s -b "$JAR_A" "$BASE/api/v1/farm/fields?owner=FARM_B")
expect "farm-a-asks-farm-b-list" "$CROSS_LIST" 'forbidden'
CROSS_ID=$(curl -s -b "$JAR_A" "$BASE/api/v1/farm/fields/FB1")
expect "farm-a-direct-id-farm-b" "$CROSS_ID" 'not_found'
if [[ "$CROSS_ID" == *"FARM_B"* || "$CROSS_ID" == *"Prairie Demo Farm B"* ]]; then
    echo "FAIL: cross-tenant 404 leaks tenant identity: $CROSS_ID"; FAILED=1
else
    echo "PASS: cross-tenant 404 leaks no tenant identity"
fi
EXPORT_A=$(curl -s -b "$JAR_A" "$BASE/api/v1/farm/export.csv")
if [[ "$EXPORT_A" == *"FB1"* ]]; then
    echo "FAIL: farm A export contains farm B rows"; FAILED=1
else
    echo "PASS: farm A export contains only own rows ($(echo "$EXPORT_A" | wc -l) lines)"
fi
RAW_TWIN=$(curl -s -b "$JAR_P" "$BASE/api/v1/farm/fields")
expect "provider-asks-raw-twin" "$RAW_TWIN" 'farm_org_required'
# platform admin has no farm.read (no universal read):
JAR_S=$(mktemp); login "$JAR_S" U_PLATFORM > /dev/null
ADMIN_TWIN=$(curl -s -b "$JAR_S" "$BASE/api/v1/farm/fields")
expect "platform-admin-no-universal-read" "$ADMIN_TWIN" 'farm_org_required'

note "T03 — consent grant FARM_A->IND_A, wrong recipient and wrong scope denied"
CREATE=$(curl -s -b "$JAR_A" -H "X-CSRF-Token: $(csrf "$JAR_A")" -H 'Content-Type: application/json' -H 'Idempotency-Key: acceptance-t03' \
    -d '{"purpose":"SERVICE","recipient_org_ref":"IND_A","field_refs":["F1"],"categories":["request_summary"],"expires_at":"2027-06-01T00:00:00+00:00"}' \
    "$BASE/api/v1/governance/consent")
expect "grant-created" "$CREATE" '"status":"ACTIVE"'
GRANT_ID=$(printf '%s' "$CREATE" | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")
VIEW_P=$(curl -s -b "$JAR_P" "$BASE/api/v1/governance/consent/$GRANT_ID/data")
expect "recipient-view-sanitized" "$VIEW_P" '"field_ref":"F1"'
if [[ "$VIEW_P" == *"geometry"* ]]; then
    echo "FAIL: sanitized projection leaks geometry"; FAILED=1
else
    echo "PASS: sanitized projection exposes no geometry"
fi
VIEW_B=$(curl -s -b "$JAR_B" "$BASE/api/v1/governance/consent/$GRANT_ID/data")
expect "other-provider-denied-non-disclosing" "$VIEW_B" 'not_found'
RECEIVED=$(curl -s -b "$JAR_P" "$BASE/api/v1/governance/consent/received")
expect "received-panel" "$RECEIVED" '"owner_org":{"ref":"FARM_A"'

note "T04 — inject clock past expiry, then revoke a fresh grant"
# The demo clock is a demo-operator operation (review-01 Task 2): the
# platform admin session sets it; a time jump also expires that session,
# so the operator re-signs-in before clearing.
CLOCK_SET=$(curl -s -b "$JAR_S" -H "X-CSRF-Token: $(csrf "$JAR_S")" -H 'Content-Type: application/json' -d '{"now":"2027-07-01T00:00:00+00:00"}' "$BASE/api/v1/demo/clock")
expect "demo-clock-injected" "$CLOCK_SET" '"injected":true'
# provider re-signs-in under the advanced clock, then access must be denied:
rm -f "$JAR_P"; login "$JAR_P" U_IND_A_DISPATCH > /dev/null
EXPIRED=$(curl -s -b "$JAR_P" "$BASE/api/v1/governance/consent/$GRANT_ID/data")
expect "expired-grant-denied" "$EXPIRED" 'consent_expired'
rm -f "$JAR_S"; login "$JAR_S" U_PLATFORM > /dev/null
curl -s -b "$JAR_S" -X DELETE -H "X-CSRF-Token: $(csrf "$JAR_S")" "$BASE/api/v1/demo/clock" > /dev/null
# fresh grant + revoke with correct version:
rm -f "$JAR_P"; login "$JAR_P" U_IND_A_DISPATCH > /dev/null
CREATE2=$(curl -s -b "$JAR_A" -H "X-CSRF-Token: $(csrf "$JAR_A")" -H 'Content-Type: application/json' \
    -d '{"purpose":"SERVICE","recipient_org_ref":"IND_A","field_refs":["F1"],"categories":["request_summary"]}' \
    "$BASE/api/v1/governance/consent")
GRANT2=$(printf '%s' "$CREATE2" | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")
REVOKE=$(curl -s -b "$JAR_A" -H "X-CSRF-Token: $(csrf "$JAR_A")" -H 'Content-Type: application/json' -H 'Idempotency-Key: acceptance-revoke' \
    -d '{"expected_version":1}' "$BASE/api/v1/governance/consent/$GRANT2/revoke")
expect "revoke-ok" "$REVOKE" '"status":"REVOKED"'
rm -f "$JAR_P"; login "$JAR_P" U_IND_A_DISPATCH > /dev/null
AFTER_REVOKE=$(curl -s -b "$JAR_P" "$BASE/api/v1/governance/consent/$GRANT2/data")
expect "revoked-grant-denied" "$AFTER_REVOKE" 'consent_revoked'

note "T05 — stale version conflict, self-promotion, nonmember mutation"
STALE=$(curl -s -b "$JAR_A" -H "X-CSRF-Token: $(csrf "$JAR_A")" -H 'Content-Type: application/json' \
    -d '{"expected_version":1}' "$BASE/api/v1/governance/consent/$GRANT2/revoke")
expect "stale-version-conflict" "$STALE" 'stale_version'
SELF_PROMO=$(curl -s -b "$JAR_A" "$BASE/api/v1/governance/members" | python3 -c "
import json,sys
items = json.load(sys.stdin)['items']
print(next(m['membership_id'] for m in items if m['user_ref']=='U_FARM_A_OWNER'))")
SELF=$(curl -s -b "$JAR_A" -X PATCH -H "X-CSRF-Token: $(csrf "$JAR_A")" -H 'Content-Type: application/json' \
    -d '{"role":"FARM_MANAGER"}' "$BASE/api/v1/governance/members/$SELF_PROMO")
expect "no-self-promotion" "$SELF" 'self_modification_forbidden'
NONMEMBER=$(curl -s -b "$JAR_B" -X PATCH -H "X-CSRF-Token: $(csrf "$JAR_B")" -H 'Content-Type: application/json' \
    -d '{"is_active":false}' "$BASE/api/v1/governance/members/$SELF_PROMO")
expect "nonmember-mutation-denied" "$NONMEMBER" 'not_found'

note "T06 — audit trail, idempotent retries, demo isolation"
AUDIT=$(curl -s -b "$JAR_A" "$BASE/api/v1/governance/audit")
expect "audit-has-login" "$AUDIT" 'auth.login'
expect "audit-has-consent" "$AUDIT" 'consent.created'
if [[ "$AUDIT" == *'U_PLATFORM'* ]]; then
    echo "FAIL: farm A audit shows platform events (scope leak)"; FAILED=1
else
    echo "PASS: farm A audit scoped to farm A only"
fi
RETRY=$(curl -s -b "$JAR_A" -H "X-CSRF-Token: $(csrf "$JAR_A")" -H 'Content-Type: application/json' -H 'Idempotency-Key: acceptance-revoke' \
    -d '{"expected_version":99}' "$BASE/api/v1/governance/consent/$GRANT2/revoke")
expect "idempotent-revoke-retry" "$RETRY" '"state_version":2'
GRANTS=$(curl -s -b "$JAR_A" "$BASE/api/v1/governance/consent")
SERVICE_COUNT=$(printf '%s' "$GRANTS" | python3 -c "
import json,sys
items = [g for g in json.load(sys.stdin)['items'] if g['purpose']=='SERVICE']
print(len(items))")
expect "no-duplicate-grants" "count=$SERVICE_COUNT" 'count=2'
DEMO_DISABLED=$(PRAIRIEOPS_PORT=$PORT curl -s "$BASE/api/v1/demo/personas")
# (still demo mode here) — non-demo behavior is proven by the test suite;
# on this demo server the helper is enabled:
expect "demo-helper-enabled-in-demo" "$DEMO_DISABLED" '"demo_password_hint"'

stop_server
PRAIRIEOPS_DEMO_MODE=false uvicorn api.app.main:app --host 127.0.0.1 --port "$PORT" --log-level warning &
SERVER_PID=$!
for _ in $(seq 1 40); do curl -s -o /dev/null "$BASE/api/v1/health" && break; sleep 0.25; done
NONDEMO=$(curl -s "$BASE/api/v1/demo/personas")
expect "demo-helper-disabled-outside-demo" "$NONDEMO" 'demo_disabled'
NONDEMO_LOGIN=$(curl -s -H 'Content-Type: application/json' -d '{"ref":"U_FARM_A_OWNER","password":"demo-U_FARM_A_OWNER"}' "$BASE/api/v1/auth/login")
expect "demo-login-disabled-outside-demo" "$NONDEMO_LOGIN" 'demo_disabled'
stop_server
rm -f data/acceptance_p01.db

note "Result"
if [[ "$FAILED" -eq 0 ]]; then
    echo "P01 ACCEPTANCE: ALL CHECKS PASSED"
    exit 0
fi
echo "P01 ACCEPTANCE: FAILURES PRESENT"
exit 1
