#!/usr/bin/env bash
# P05 acceptance evidence runner (master-plan/phases/P05_ECONOMICS_DECISIONS.md,
# T01–T06). Executes the economics/decision acceptance scenarios against a
# live uvicorn server: the fixture-exact comparator arithmetic and
# validation, immutable scenario branches, the approval matrix, and the
# outcome ledger with replanning. Exit code is 0 only if every check
# behaves as required.
# Usage: bash scripts/acceptance_p05.sh | tee docs/reports/assets_p05/acceptance_output.txt
set -uo pipefail
cd "$(dirname "$0")/.."

PORT="${PRAIRIEOPS_PORT:-8147}"
BASE="http://127.0.0.1:${PORT}"
FAILED=0
JAR_A=$(mktemp)
JAR_OP=$(mktemp)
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
trap stop_server EXIT

note "P05 — isolated acceptance database: migrate + seed (PUBLIC signals mode)"
export PRAIRIEOPS_DATABASE_URL="${PRAIRIEOPS_DATABASE_URL:-sqlite:///./data/acceptance_p05.db}"
rm -f data/acceptance_p05.db
alembic upgrade head 2>&1 | tail -1
PRAIRIEOPS_DATABASE_URL="$PRAIRIEOPS_DATABASE_URL" python3 scripts/seed.py | tail -n +2
start_server "$PORT" PRAIRIEOPS_SIGNALS_MODE=PUBLIC

login "$JAR_A" "$BASE" "U_FARM_A_OWNER" > /dev/null
login "$JAR_OP" "$BASE" "U_FARM_A_OPERATOR" > /dev/null

note "P05-T01 — economics fixture p=0.4: CAD 6400 vs 5100, modeled advantage 1300"
T01=$(post "$JAR_A" "$BASE" /api/v1/economics/compare '{"baseline":{"exposed_ac":400,"incremental_service_cad":0},"alternative":{"exposed_ac":100,"incremental_service_cad":3500},"assumed_conditional_loss_cad_per_ac":40,"event_probability":0.4}')
expect "t01-baseline-6400" "$T01" '"total_cad":"6400.00"'
expect "t01-alternative-5100" "$T01" '"total_cad":"5100.00"'
expect "t01-modeled-advantage-1300" "$T01" '"modeled_advantage_cad":"1300.00"'
expect "t01-modeled-not-observed" "$T01" 'NOT an observed or realized saving'
expect "t01-break-even-present" "$T01" '"break_even_probability":"0.2916666667"'

note "P05-T02 — p=0.1 and p=0, break-even 0.2916667 within tolerance"
T02A=$(post "$JAR_A" "$BASE" /api/v1/economics/compare '{"baseline":{"exposed_ac":400,"incremental_service_cad":0},"alternative":{"exposed_ac":100,"incremental_service_cad":3500},"assumed_conditional_loss_cad_per_ac":40,"event_probability":0.1}')
expect "t02-p01-baseline-1600" "$T02A" '"total_cad":"1600.00"'
expect "t02-p01-alternative-3900" "$T02A" '"total_cad":"3900.00"'
expect "t02-p01-advantage-2300" "$T02A" '"modeled_advantage_cad":"-2300.00"'
T02B=$(post "$JAR_A" "$BASE" /api/v1/economics/compare '{"baseline":{"exposed_ac":400,"incremental_service_cad":0},"alternative":{"exposed_ac":100,"incremental_service_cad":3500},"assumed_conditional_loss_cad_per_ac":40,"event_probability":0}')
expect "t02-p0-baseline-0" "$T02B" '"total_cad":"0.00"'
expect "t02-p0-alternative-3500" "$T02B" '"total_cad":"3500.00"'
expect "t02-p0-advantage-3500" "$T02B" '"modeled_advantage_cad":"-3500.00"'

note "P05-T03 — invalid costs/probabilities/distributions; zero exposure difference"
T03A=$(post "$JAR_A" "$BASE" /api/v1/economics/compare '{"baseline":{"exposed_ac":400,"incremental_service_cad":-1},"alternative":{"exposed_ac":100},"assumed_conditional_loss_cad_per_ac":40,"event_probability":0.4}')
expect "t03-negative-cost-rejected" "$T03A" '"code":"invalid_input"'
expect "t03-negative-cost-specific" "$T03A" 'must be nonnegative'
T03B=$(post "$JAR_A" "$BASE" /api/v1/economics/compare '{"baseline":{"exposed_ac":400},"alternative":{"exposed_ac":100},"assumed_conditional_loss_cad_per_ac":40,"event_probability":1.5}')
expect "t03-invalid-probability-rejected" "$T03B" 'Input should be less than or equal to 1"'
T03C=$(post "$JAR_A" "$BASE" /api/v1/economics/compare '{"baseline":{"exposed_ac":400},"alternative":{"exposed_ac":100},"assumed_conditional_loss_cad_per_ac":40,"scenarios":[{"id":"a","event_probability":0.5},{"id":"b","event_probability":0.4}]}')
expect "t03-distribution-not-summing-to-1-rejected" "$T03C" 'sum to 1'
T03D=$(post "$JAR_A" "$BASE" /api/v1/economics/compare '{"baseline":{"exposed_ac":400},"alternative":{"exposed_ac":400,"incremental_service_cad":100},"assumed_conditional_loss_cad_per_ac":40,"event_probability":0.4}')
expect "t03-zero-exposure-difference-no-break-even" "$T03D" '"status":"NOT_APPLICABLE"'

note "P05-T04 — scenario branches: baseline immutable, no live record changed"
INGEST=$(post "$JAR_A" "$BASE" /api/v1/signals/public/ingest '{"source_name":"ECCC manual download","license":"Open Government Licence – Canada","records":[{"variable":"precip_probability","value":0.2,"unit":"fraction","issued_at":"2026-12-24T08:00:00Z","valid_from":"2027-09-15T13:30:00Z","valid_to":"2027-09-15T18:30:00Z"}]}')
expect "t04-ingest-ok" "$INGEST" '"inserted":1'
for F in F1 F2; do
    post "$JAR_A" "$BASE" /api/v1/signals/readiness "{\"field_ref\":\"$F\",\"status\":\"READY\"}" > /dev/null
    post "$JAR_A" "$BASE" /api/v1/signals/windows/evaluate "{\"field_ref\":\"$F\",\"window_start\":\"2027-09-15T14:00:00Z\",\"window_end\":\"2027-09-15T18:00:00Z\",\"slot_minutes\":60}" > /dev/null
done
for F in F1 F2; do
    for W in $(get "$JAR_A" "$BASE" "/api/v1/signals/windows?field_ref=$F" | python3 -c "
import json,sys
for w in json.load(sys.stdin)['items']:
    if w['provenance']=='FORECAST_CANDIDATE' and w['result']=='ELIGIBLE' and not w['stale'] and not w['expired']:
        print(w['id'])
"); do
        V=$(get "$JAR_A" "$BASE" "/api/v1/signals/windows" | python3 -c "
import json,sys
print(next(w['state_version'] for w in json.load(sys.stdin)['items'] if w['id']=='$W'))")
        post "$JAR_A" "$BASE" /api/v1/signals/windows/confirm "{\"assessment_id\":\"$W\",\"expected_state_version\":$V}" > /dev/null
    done
done
post "$JAR_A" "$BASE" /api/v1/farm/storage '{"ref":"BIN1","kind":"STORAGE","name":"Grain bin","capacity_tonnes":320}' > /dev/null
PLAN=$(post "$JAR_A" "$BASE" /api/v1/plans/generate '{"source":"FARM_DATA","travel_setup_minutes":0,"yield_t_per_ac":2.0,"usable_storage_tonnes":320.0,"haul_capacity_tonnes_per_slot":500.0}')
expect "t04-plan-execution-ready" "$PLAN" '"execution_ready":true'
PLAN_ID=$(echo "$PLAN" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
SNAP_ID=$(echo "$PLAN" | python3 -c 'import json,sys; print(json.load(sys.stdin)["snapshot_id"])')
SNAP_BEFORE=$(get "$JAR_A" "$BASE" "/api/v1/plans/snapshots/$SNAP_ID")
FIELDS_BEFORE=$(get "$JAR_A" "$BASE" /api/v1/farm/fields)
BRANCH=$(post "$JAR_A" "$BASE" /api/v1/economics/scenarios "{\"name\":\"C1 outage what-if\",\"base_plan_id\":\"$PLAN_ID\",\"changes\":{\"machine_outages\":[{\"machine_id\":\"C1\",\"slots\":[1,2]}]}}")
expect "t04-branch-modeled" "$BRANCH" '"modeled":true'
expect "t04-branch-note" "$BRANCH" 'MODELED what-if output'
BRANCH_FULFILLED=$(echo "$BRANCH" | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["totals"]["fulfilled_ac"])')
PLAN_FULFILLED=$(echo "$PLAN" | python3 -c 'import json,sys; print(json.load(sys.stdin)["totals"]["fulfilled_ac"])')
if python3 -c "import sys; sys.exit(0 if $BRANCH_FULFILLED < $PLAN_FULFILLED else 1)"; then
    echo "PASS: t04-modeled-branch-schedules-less -> $BRANCH_FULFILLED < $PLAN_FULFILLED"
else
    echo "FAIL: t04-modeled-branch-schedules-less -> $BRANCH_FULFILLED (expected < $PLAN_FULFILLED)"
    FAILED=1
fi
SNAP_AFTER=$(get "$JAR_A" "$BASE" "/api/v1/plans/snapshots/$SNAP_ID")
if [[ "$SNAP_BEFORE" == "$SNAP_AFTER" ]]; then
    echo "PASS: t04-baseline-snapshot-byte-identical"
else
    echo "FAIL: t04-baseline-snapshot-byte-identical"
    FAILED=1
fi
FIELDS_AFTER=$(get "$JAR_A" "$BASE" /api/v1/farm/fields)
if [[ "$FIELDS_BEFORE" == "$FIELDS_AFTER" ]]; then
    echo "PASS: t04-no-live-record-changed"
else
    echo "FAIL: t04-no-live-record-changed"
    FAILED=1
fi
BRANCH_ID=$(echo "$BRANCH" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
DISCARD=$(post "$JAR_A" "$BASE" "/api/v1/economics/scenarios/$BRANCH_ID/discard" '{}')
expect "t04-discard-status" "$DISCARD" '"status":"DISCARDED"'
SNAP_AFTER2=$(get "$JAR_A" "$BASE" "/api/v1/plans/snapshots/$SNAP_ID")
if [[ "$SNAP_BEFORE" == "$SNAP_AFTER2" ]]; then
    echo "PASS: t04-baseline-still-immutable-after-discard"
else
    echo "FAIL: t04-baseline-still-immutable-after-discard"
    FAILED=1
fi

note "P05-T05 — approval matrix: exact authorized candidate only"
APPROVE=$(post "$JAR_A" "$BASE" "/api/v1/plans/$PLAN_ID/approve" '{"expected_version":1,"rationale":"dry window, full crew"}')
expect "t05-exact-approval-active" "$APPROVE" '"status":"ACTIVE"'
STALE=$(post "$JAR_A" "$BASE" "/api/v1/plans/$PLAN_ID/approve" '{"expected_version":4,"rationale":"stale"}')
expect "t05-stale-version-rejected" "$STALE" '"code":"version_conflict"'
UNAUTHORIZED=$(post "$JAR_OP" "$BASE" "/api/v1/plans/$PLAN_ID/approve" '{"expected_version":1,"rationale":"not my call"}')
expect "t05-unauthorized-role-rejected" "$UNAUTHORIZED" '"code":"forbidden"'
# unmodeled-constraint plan (no capacity inputs) cannot be approved
BLOCKED_PLAN=$(post "$JAR_A" "$BASE" /api/v1/plans/generate '{"source":"FARM_DATA"}')
BLOCKED_ID=$(echo "$BLOCKED_PLAN" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
BLOCKED_APPROVE=$(post "$JAR_A" "$BASE" "/api/v1/plans/$BLOCKED_ID/approve" '{"expected_version":1}')
expect "t05-unknown-constraints-block" "$BLOCKED_APPROVE" '"code":"unknown_hard_constraints"'
# partial candidate: C1 down after 14:00-15:00
for ROW in $(get "$JAR_A" "$BASE" /api/v1/farm/availability | python3 -c "
import json,sys
for r in json.load(sys.stdin)['items']:
    if r['resource_type']=='MACHINE':
        print(r['id'])"); do
    curl -s -b "$JAR_A" -X DELETE -H "X-CSRF-Token: $(csrf "$JAR_A")" "$BASE/api/v1/farm/availability/$ROW" > /dev/null
done
post "$JAR_A" "$BASE" /api/v1/farm/availability '{"resource_type":"MACHINE","resource_ref":"C1","start_at":"2027-09-15T14:00:00Z","end_at":"2027-09-15T15:00:00Z"}' > /dev/null
PARTIAL_PLAN=$(post "$JAR_A" "$BASE" /api/v1/plans/generate '{"source":"FARM_DATA","travel_setup_minutes":0,"yield_t_per_ac":2.0,"usable_storage_tonnes":320.0,"haul_capacity_tonnes_per_slot":500.0}')
PARTIAL_ID=$(echo "$PARTIAL_PLAN" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
PARTIAL_NOACK=$(post "$JAR_A" "$BASE" "/api/v1/plans/$PARTIAL_ID/approve" '{"expected_version":1}')
expect "t05-partial-without-acknowledgment-rejected" "$PARTIAL_NOACK" '"code":"partial_needs_acknowledgment"'
ACKS=$(echo "$PARTIAL_PLAN" | python3 -c '
import json, sys
plan = json.load(sys.stdin)
print(json.dumps([{"task_id": u["task_id"], "unmet_ac": u["unmet_ac"]} for u in plan["unmet"]]))')
PARTIAL_ACK=$(post "$JAR_A" "$BASE" "/api/v1/plans/$PARTIAL_ID/approve" "{\"expected_version\":1,\"partial\":true,\"acknowledged_unmet\":$ACKS,\"rationale\":\"accepting the outage\"}")
expect "t05-partial-with-acknowledgment-approved" "$PARTIAL_ACK" '"partial":true'
WITHDRAW=$(post "$JAR_A" "$BASE" "/api/v1/decisions/$(echo "$APPROVE" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')/withdraw" '{"reason":"operator unavailable"}')
expect "t05-withdraw-with-reason" "$WITHDRAW" '"status":"WITHDRAWN"'

note "P05-T06 — actual 40 ac with provenance, planned vs observed, replan without double counting"
OUTCOME=$(post "$JAR_A" "$BASE" /api/v1/outcomes "{\"plan_id\":\"$PARTIAL_ID\",\"task_ref\":\"F1\",\"completed_area_ac\":40.0,\"hours\":1.5,\"cost_cad\":300.0,\"evidence_type\":\"INVOICE\",\"evidence_ref\":\"INV-2027-0915-01\"}")
expect "t06-outcome-recorded-with-provenance" "$OUTCOME" '"evidence_type":"INVOICE"'
LEDGER=$(get "$JAR_A" "$BASE" "/api/v1/outcomes?plan_id=$PARTIAL_ID")
expect "t06-ledger-observed-40" "$LEDGER" '"F1":40.0'
expect "t06-ledger-modeled-beside" "$LEDGER" 'modeled plan totals'
expect "t06-ledger-never-causal" "$LEDGER" 'never proof of causal savings'
DOUBLE=$(post "$JAR_A" "$BASE" /api/v1/outcomes "{\"plan_id\":\"$PARTIAL_ID\",\"task_ref\":\"F1\",\"completed_area_ac\":500.0}")
expect "t06-double-counting-rejected" "$DOUBLE" '"code":"aggregate_limit_exceeded"'
REPLAN=$(post "$JAR_A" "$BASE" "/api/v1/plans/$PARTIAL_ID/replan" '{"performed_ac":{"F1":40.0}}')
expect "t06-replan-is-candidate" "$REPLAN" '"plan_type":"REPLAN"'
REPLAN_F1=$(echo "$REPLAN" | python3 -c 'import json,sys; print(json.load(sys.stdin)["totals"]["by_task_ac"]["F1"])')
# The recorded 40 ac reduce F1's remaining from 80 to 40; the candidate
# schedules exactly the reduced remainder — never the recorded work again
# (no double counting) and never a resurrection of the full 80.
if python3 -c "import sys; sys.exit(0 if abs($REPLAN_F1 - 40.0) < 0.01 else 1)"; then
    echo "PASS: t06-recorded-work-not-rescheduled -> F1 $REPLAN_F1 (remaining 40, recorded work excluded)"
else
    echo "FAIL: t06-recorded-work-not-rescheduled -> F1 $REPLAN_F1 (expected 40.0 — the reduced remainder)"
    FAILED=1
fi
DECISIONS=$(get "$JAR_A" "$BASE" /api/v1/decisions)
REPLAN_ID=$(echo "$REPLAN" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
if [[ "$DECISIONS" != *"$REPLAN_ID"* ]]; then
    echo "PASS: t06-no-auto-approval"
else
    echo "FAIL: t06-no-auto-approval"
    FAILED=1
fi

stop_server
note "P05 summary"
if [[ "$FAILED" -eq 0 ]]; then
    echo "P05 ACCEPTANCE: ALL CHECKS PASSED"
    exit 0
fi
echo "P05 ACCEPTANCE: FAILURES PRESENT"
exit 1
