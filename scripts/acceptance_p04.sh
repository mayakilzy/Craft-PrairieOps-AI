#!/usr/bin/env bash
# P04 acceptance evidence runner (master-plan/phases/P04_HARVEST_OPTIMIZER.md,
# T01–T07). Executes the harvest-planner acceptance scenarios against a live
# uvicorn server with curl (fixture variants and the farm-data lifecycle) plus
# the real engine/verifier module checks (corrupted output, timeout honesty,
# determinism, randomized instances). Exit code is 0 only if every check
# behaves as required.
# Usage: bash scripts/acceptance_p04.sh | tee docs/reports/assets_p04/acceptance_output.txt
set -uo pipefail
cd "$(dirname "$0")/.."

PORT="${PRAIRIEOPS_PORT:-8146}"
BASE="http://127.0.0.1:${PORT}"
FAILED=0
JAR_A=$(mktemp)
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
patch() { # patch <jar> <base> <path> <json> -> body
    curl -s -b "$1" -X PATCH -H "X-CSRF-Token: $(csrf "$1")" -H 'Content-Type: application/json' -d "$4" "$2$3"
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
# fixture_case <variant-id> -> the immutable fixture with one variant's
# changes applied, as the CASE source expects it.
fixture_case() {
    python3 - "$1" << 'PYEOF'
import json, sys
from pathlib import Path
case = json.loads((Path("master-plan/fixtures/planner_case.json")).read_text())
variant = next(v for v in case["variants"] if v["id"] == sys.argv[1])
changes = variant["changes"]
if changes.get("C1_unavailable_slots"):
    case["disruptions"] = [{"resource_type": "MACHINE", "ref": "C1",
                            "slots": changes["C1_unavailable_slots"], "cause": "outage"}]
if changes.get("additional_machine"):
    case["machines"] = case["machines"] + [changes["additional_machine"]]
if changes.get("additional_operator"):
    case["operators"] = case["operators"] + [changes["additional_operator"]]
print(json.dumps(case))
PYEOF
}

note "P04 — isolated acceptance database: migrate + seed (PUBLIC signals mode)"
export PRAIRIEOPS_DATABASE_URL="${PRAIRIEOPS_DATABASE_URL:-sqlite:///./data/acceptance_p04.db}"
rm -f data/acceptance_p04.db
alembic upgrade head 2>&1 | tail -1
PRAIRIEOPS_DATABASE_URL="$PRAIRIEOPS_DATABASE_URL" python3 scripts/seed.py | tail -n +2
start_server "$PORT" PRAIRIEOPS_SIGNALS_MODE=PUBLIC

note "login (farm A owner)"
LOGIN_A=$(login "$JAR_A" "$BASE" U_FARM_A_OWNER)
expect "login-farm-a-owner" "$LOGIN_A" '"role":"FARM_OWNER"'

note "T01 — reference fixture BASELINE: 160 ac fulfilled, 0 unmet, ≤40 ac/slot"
GEN1=$(post "$JAR_A" "$BASE" /api/v1/plans/generate "{\"source\":\"CASE\",\"case\":$(fixture_case BASELINE)}")
expect "t01-status-ok" "$GEN1" '"status":"OK"'
expect "t01-fulfilled-160" "$GEN1" '"fulfilled_ac":160.0'
expect "t01-unmet-0" "$GEN1" '"unmet_ac":0.0'
expect "t01-f1-80" "$GEN1" '"F1":80.0'
expect "t02-f2-80" "$GEN1" '"F2":80.0'
expect "t01-verified" "$GEN1" '"verified":true'
expect "t01-no-optimality-claim" "$GEN1" '"optimality_claimed":false'

note "T02 — fixture OUTAGE slots 1–2: 80 ac fulfilled, 80 unmet, no work in outage"
GEN2=$(post "$JAR_A" "$BASE" /api/v1/plans/generate "{\"source\":\"CASE\",\"case\":$(fixture_case OUTAGE)}")
expect "t02-status-partial" "$GEN2" '"status":"PARTIAL"'
expect "t02-fulfilled-80" "$GEN2" '"fulfilled_ac":80.0'
expect "t02-unmet-80" "$GEN2" '"unmet_ac":80.0'
expect "t02-f1-40" "$GEN2" '"F1":40.0'
expect "t02-f2-40" "$GEN2" '"F2":40.0'
NO_OUTAGE_WORK=$(printf '%s' "$GEN2" | python3 -c "
import json, sys
body = json.load(sys.stdin)
print('OUTAGE-VIOLATION' if any(a['slot'] in (1, 2) for a in body['assignments']) else 'clean')")
expect "t02-no-work-during-outage" "$NO_OUTAGE_WORK" 'clean'

note "T03 — fixture CONTRACTOR machine+operator slots 1–2: full 160 restored"
GEN3=$(post "$JAR_A" "$BASE" /api/v1/plans/generate "{\"source\":\"CASE\",\"case\":$(fixture_case CONTRACTOR)}")
expect "t03-status-ok" "$GEN3" '"status":"OK"'
expect "t03-fulfilled-160" "$GEN3" '"fulfilled_ac":160.0'
expect "t03-unmet-0" "$GEN3" '"unmet_ac":0.0'
expect "t03-verified-no-duplicates" "$GEN3" '"verified":true'

note "T04 — invalid inputs rejected structurally; honest unmet otherwise"
NEG_RATE=$(post "$JAR_A" "$BASE" /api/v1/plans/generate '{"source":"CASE","case":{"horizon_start":"2027-09-15T14:00:00Z","slot_count":2,"tasks":[{"id":"F1","remaining_area_ac":40,"eligible_slots":[0,1],"required_capability":"HARVEST"}],"machines":[{"id":"C1","capabilities":["HARVEST"],"rate_ac_per_h":-5,"available_slots":[0,1]}],"operators":[{"id":"O1","capabilities":["HARVEST"],"available_slots":[0,1],"max_scheduled_hours":4}]}}')
expect "t04-negative-rate-rejected" "$NEG_RATE" '"code":"invalid_input"'
expect "t04-negative-rate-is-the-specific-defect" "$NEG_RATE" 'rate_ac_per_h must be positive'
UNREADY=$(post "$JAR_A" "$BASE" /api/v1/plans/generate '{"source":"CASE","case":{"horizon_start":"2027-09-15T14:00:00Z","slot_count":2,"tasks":[{"id":"F1","remaining_area_ac":40,"readiness":"NOT_READY","eligible_slots":[0,1]}],"machines":[{"id":"C1","capabilities":["HARVEST"],"rate_ac_per_h":40,"available_slots":[0,1]}],"operators":[{"id":"O1","capabilities":["HARVEST"],"available_slots":[0,1],"max_scheduled_hours":4}]}}')
expect "t04-unready-field-honest-unmet" "$UNREADY" 'READINESS_NOT_CONFIRMED'
expect "t04-unready-no-work" "$UNREADY" '"fulfilled_ac":0.0'
NO_MATCH_OP=$(post "$JAR_A" "$BASE" /api/v1/plans/generate '{"source":"CASE","case":{"horizon_start":"2027-09-15T14:00:00Z","slot_count":2,"tasks":[{"id":"F1","remaining_area_ac":40,"required_capability":"SPRAY","eligible_slots":[0,1]}],"machines":[{"id":"C1","capabilities":["HARVEST"],"rate_ac_per_h":40,"available_slots":[0,1]}],"operators":[{"id":"O1","capabilities":["HARVEST"],"available_slots":[0,1],"max_scheduled_hours":4}]}}')
expect "t04-no-matching-operator-unmet" "$NO_MATCH_OP" 'NO_CAPABLE_MACHINE'
BAD_SLOTS=$(post "$JAR_A" "$BASE" /api/v1/plans/generate '{"source":"CASE","case":{"horizon_start":"2027-09-15T14:00:00Z","slot_count":2,"tasks":[{"id":"F1","remaining_area_ac":40,"eligible_slots":[5]}],"machines":[{"id":"C1","capabilities":["HARVEST"],"rate_ac_per_h":40,"available_slots":[0,1]}],"operators":[{"id":"O1","capabilities":["HARVEST"],"available_slots":[0,1],"max_scheduled_hours":4}]}}')
expect "t04-invalid-window-rejected" "$BAD_SLOTS" '"code":"invalid_input"'

note "T05/T06 — engine-level checks (real modules): overruns, corruption, timeout, determinism, randomized"
if python3 scripts/p04_acceptance_checks.py; then
    echo "PASS: T05/T06 engine-level checks completed (see lines above)"
else
    echo "FAIL: T05/T06 engine-level checks failed"
    FAILED=1
fi

note "T07 — record work, disruption replan: snapshot immutable, performed work excluded"
NOW_UTC=$(python3 -c "import datetime; print(datetime.datetime.now(datetime.UTC).isoformat())")
ING=$(post "$JAR_A" "$BASE" /api/v1/signals/public/ingest "{\"source_name\":\"ECCC manual download\",\"license\":\"Open Government Licence – Canada\",\"records\":[{\"variable\":\"precip_probability\",\"value\":0.2,\"unit\":\"fraction\",\"issued_at\":\"$NOW_UTC\",\"valid_from\":\"2027-09-15T13:30:00Z\",\"valid_to\":\"2027-09-15T18:30:00Z\"}]}")
expect "t07-public-ingest" "$ING" '"inserted":'
for FIELD in F1 F2; do
    RD=$(post "$JAR_A" "$BASE" /api/v1/signals/readiness "{\"field_ref\":\"$FIELD\",\"status\":\"READY\"}")
    expect "t07-readiness-$FIELD" "$RD" '"status":"READY"'
    EV=$(post "$JAR_A" "$BASE" /api/v1/signals/windows/evaluate "{\"field_ref\":\"$FIELD\",\"window_start\":\"2027-09-15T14:00:00Z\",\"window_end\":\"2027-09-15T18:00:00Z\",\"slot_minutes\":60}")
    expect "t07-evaluate-$FIELD" "$EV" '"result":"ELIGIBLE"'
done
for FIELD in F1 F2; do
    WINS=$(get "$JAR_A" "$BASE" "/api/v1/signals/windows?field_ref=$FIELD")
    # confirm every fresh eligible candidate: "id version" per line
    CANDIDATES=$(printf '%s' "$WINS" | python3 -c "
import json, sys
items = json.load(sys.stdin)['items']
for w in items:
    if w['provenance'] == 'FORECAST_CANDIDATE' and w['result'] == 'ELIGIBLE' and not w['stale'] and not w['expired']:
        print(w['id'], w['state_version'])")
    CONFIRMED=0
    while read -r WID WVER; do
        [[ -z "$WID" ]] && continue
        RES=$(post "$JAR_A" "$BASE" /api/v1/signals/windows/confirm "{\"assessment_id\":\"$WID\",\"expected_state_version\":$WVER}")
        if [[ "$RES" == *'"execution_ready"'* ]]; then
            CONFIRMED=$((CONFIRMED + 1))
        fi
    done <<< "$CANDIDATES"
    expect "t07-confirm-windows-$FIELD" "$CONFIRMED" '4'
done
PLAN=$(post "$JAR_A" "$BASE" /api/v1/plans/generate '{"source":"FARM_DATA"}')
expect "t07-farm-plan-160" "$PLAN" '"fulfilled_ac":160.0'
PLAN_ID=$(printf '%s' "$PLAN" | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")
SNAP_ID=$(printf '%s' "$PLAN" | python3 -c "import json,sys; print(json.load(sys.stdin)['snapshot_id'])")
SNAP_BEFORE=$(get "$JAR_A" "$BASE" "/api/v1/plans/snapshots/$SNAP_ID")

# Record performed work on F1 through the real P02 task endpoint.
TASKS_ALL=$(get "$JAR_A" "$BASE" "/api/v1/farm/tasks")
TASK_VER=$(printf '%s' "$TASKS_ALL" | python3 -c "
import json, sys
items = json.load(sys.stdin)['items']
print(next(t['state_version'] for t in items if t['ref'] == 'F1'))")
PROGRESS=$(patch "$JAR_A" "$BASE" /api/v1/farm/tasks/F1 "{\"completed_area_ac\":40.0,\"expected_version\":$TASK_VER}")
expect "t07-progress-recorded" "$PROGRESS" '"remaining_area_ac":40.0'
STALE_PLAN=$(get "$JAR_A" "$BASE" "/api/v1/plans/$PLAN_ID")
expect "t07-plan-marked-outdated" "$STALE_PLAN" '"outdated":true'

# Replan candidate: outage + recorded performed work (typed changes).
REPLAN=$(post "$JAR_A" "$BASE" "/api/v1/plans/$PLAN_ID/replan" '{"machine_outages":[{"machine_id":"C1","slots":[2,3]}],"performed_ac":{"F1":40.0}}')
expect "t07-replan-generated" "$REPLAN" '"plan_type":"REPLAN"'
expect "t07-replan-diff-present" "$REPLAN" '"diff"'
expect "t07-performed-not-rescheduled" "$REPLAN" '"F1":40.0'
SNAP_AFTER=$(get "$JAR_A" "$BASE" "/api/v1/plans/snapshots/$SNAP_ID")
if [[ "$SNAP_BEFORE" == "$SNAP_AFTER" ]]; then
    echo "PASS: t07-original-snapshot-unchanged"
else
    echo "FAIL: t07-original-snapshot-unchanged (snapshot was mutated)"
    FAILED=1
fi

stop_server
rm -f "$JAR_A"

note "===== Result ====="
if [[ "$FAILED" == "0" ]]; then
    echo "P04 ACCEPTANCE: ALL CHECKS PASSED"
    exit 0
fi
echo "P04 ACCEPTANCE: FAILURES PRESENT"
exit 1
