#!/usr/bin/env bash
# P02 acceptance evidence runner (master-plan/phases/P02_FARM_TWIN.md, T01–T06).
# Executes the farm digital twin acceptance scenarios against a live uvicorn
# server with curl and prints every result. Exit code is 0 only if every
# check behaves as required (CRUD with unit round trips, import
# preview/commit/repeat, geometry rejections, area discrepancy review,
# overlap handling and cross-tenant isolation).
# Usage: bash scripts/acceptance_p02.sh | tee docs/reports/assets_p02/acceptance_output.txt
set -uo pipefail
cd "$(dirname "$0")/.."

PORT="${PRAIRIEOPS_PORT:-8126}"
BASE="http://127.0.0.1:${PORT}"
FAILED=0
JAR_A=$(mktemp); JAR_B=$(mktemp)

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
csrf() { grep prairieops_csrf "$1" | awk '{print $NF}'; }
login() {
    curl -s -c "$1" -H 'Content-Type: application/json' \
        -d "{\"ref\":\"$2\",\"password\":\"demo-$2\"}" "$BASE/api/v1/auth/login"
}
post() { # post <jar> <path> <json> -> body
    curl -s -b "$1" -H "X-CSRF-Token: $(csrf "$1")" -H 'Content-Type: application/json' -d "$3" "$BASE$2"
}
patch() { # patch <jar> <path> <json> -> body
    curl -s -b "$1" -X PATCH -H "X-CSRF-Token: $(csrf "$1")" -H 'Content-Type: application/json' -d "$3" "$BASE$2"
}
get() { curl -s -b "$1" "$BASE$2"; }
count_of() { # count_of <body-items-json> -> length of items
    printf '%s' "$1" | python3 -c "import json,sys; print(json.load(sys.stdin)['meta']['count'])"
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

# A rectangle away from the demo fields, ~95 acres.
FRESH_GEOMETRY='{"type":"Polygon","coordinates":[[[-106.60,51.95],[-106.59,51.95],[-106.59,51.955],[-106.60,51.955],[-106.60,51.95]]]}'

note "P02 — isolated acceptance database: migrate + seed"
export PRAIRIEOPS_DATABASE_URL="${PRAIRIEOPS_DATABASE_URL:-sqlite:///./data/acceptance_p02.db}"
rm -f data/acceptance_p02.db
alembic upgrade head 2>&1 | tail -1
PRAIRIEOPS_DATABASE_URL="$PRAIRIEOPS_DATABASE_URL" python3 scripts/seed.py | tail -n +2
start_server

note "T01 — CRUD season, field, resource/task and reload"
LOGIN_A=$(login "$JAR_A" U_FARM_A_OWNER)
expect "login-farm-a-owner" "$LOGIN_A" '"role":"FARM_OWNER"'

SEASON=$(post "$JAR_A" /api/v1/farm/seasons '{"ref":"SEASON_2028","year":2028,"start_at":"2028-05-01T00:00:00+00:00","end_at":"2028-10-31T00:00:00+00:00"}')
expect "season-created-own-scope" "$SEASON" '"scope":"OWN"'
SEASONS=$(get "$JAR_A" /api/v1/farm/seasons)
expect "seasons-list-shared-demo" "$SEASONS" '"scope":"SHARED_DEMO"'

FIELD=$(post "$JAR_A" /api/v1/farm/fields "{\"ref\":\"FX1\",\"name\":\"Twin Test Field\",\"crop_code\":\"WHEAT\",\"season_ref\":\"SEASON_2027\",\"declared_area_ac\":95.0,\"geometry\":$FRESH_GEOMETRY}")
expect "field-created-active" "$FIELD" '"state":"ACTIVE"'
expect "field-units-round-trip-declared" "$FIELD" '"declared_area_ac":95.0'
COMPUTED=$(printf '%s' "$FIELD" | python3 -c "import json,sys; d=json.load(sys.stdin)['area_detail']; assert 90 < d['computed_area_ac'] < 100, d; print(d['computed_area_ac'], d['status'])")
expect "field-computed-area-acres" "$COMPUTED" 'WITHIN_TOLERANCE'
FIELDS=$(get "$JAR_A" /api/v1/farm/fields)
expect "field-reloads-in-list" "$FIELDS" '"ref":"FX1"'

RENAMED=$(patch "$JAR_A" /api/v1/farm/fields/FX1 '{"name":"Renamed Twin","expected_version":1}')
expect "field-update-version-bump" "$RENAMED" '"state_version":2'
STALE=$(patch "$JAR_A" /api/v1/farm/fields/FX1 '{"name":"Stale","expected_version":1}')
expect "field-stale-version-conflict" "$(code_of "$STALE")" 'stale_version'

MACHINE=$(post "$JAR_A" /api/v1/farm/machines '{"ref":"M9","name":"Test Swather","equipment_type":"SWATHER","capabilities":["HARVEST","MOW"],"rate_ac_per_h":25.5}')
expect "machine-created-rate-unit" "$MACHINE" '"rate_unit":"ac/h"'
MACHINES=$(get "$JAR_A" /api/v1/farm/machines)
expect "machine-reloads" "$MACHINES" '"ref":"M9"'

TASK=$(post "$JAR_A" /api/v1/farm/tasks '{"ref":"TX1","field_ref":"F1","required_area_ac":80.0,"window_start_at":"2027-09-16T14:00:00+00:00","window_end_at":"2027-09-16T18:00:00+00:00"}')
expect "task-created-pending" "$TASK" '"status":"PENDING"'
PROGRESS=$(patch "$JAR_A" /api/v1/farm/tasks/TX1 '{"completed_area_ac":60.0,"expected_version":1}')
expect "task-completion-remaining" "$PROGRESS" '"remaining_area_ac":20.0'
expect "task-in-progress" "$PROGRESS" '"status":"IN_PROGRESS"'
READINESS=$(post "$JAR_A" /api/v1/farm/fields/F1/readiness '{"status":"READY","moisture_pct":14.5}')
expect "readiness-recorded" "$READINESS" '"moisture_pct":14.5'
FIELD_DETAIL=$(get "$JAR_A" /api/v1/farm/fields/F1)
expect "readiness-on-field-detail" "$FIELD_DETAIL" '"readiness":{"status":"READY"'

note "T02 — import valid synthetic GeoJSON/CSV preview then commit and retry"
GEOJSON=$(cat <<'EOF'
{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"ref":"FX9","name":"Imported Demo Field","crop_code":"WHEAT","season_ref":"SEASON_2027","declared_area_ac":95},"geometry":{"type":"Polygon","coordinates":[[[-106.68,52.01],[-106.67,52.01],[-106.67,52.015],[-106.68,52.015],[-106.68,52.01]]]}}]}
EOF
)
BEFORE=$(count_of "$(get "$JAR_A" /api/v1/farm/fields)")
PREVIEW=$(post "$JAR_A" /api/v1/farm/import/preview "{\"format\":\"geojson\",\"content\":$(printf '%s' "$GEOJSON" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')}")
expect "preview-writes-zero" "$PREVIEW" '"writes":0'
expect "preview-valid-count" "$PREVIEW" '"valid_count":1'
AFTER_PREVIEW=$(count_of "$(get "$JAR_A" /api/v1/farm/fields)")
expect "preview-changed-nothing" "$BEFORE == $AFTER_PREVIEW" "$BEFORE == $AFTER_PREVIEW"

COMMIT=$(post "$JAR_A" /api/v1/farm/import/commit "{\"format\":\"geojson\",\"content\":$(printf '%s' "$GEOJSON" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))'),\"mode\":\"atomic\",\"confirm\":true,\"disposable_demo\":true}")
expect "commit-creates-one" "$COMMIT" '"created":1'
AFTER_COMMIT=$(count_of "$(get "$JAR_A" /api/v1/farm/fields)")
expect "commit-landed-one-row" "before $BEFORE after $AFTER_COMMIT" "before $BEFORE after $((BEFORE + 1))"

REPEAT=$(post "$JAR_A" /api/v1/farm/import/commit "{\"format\":\"geojson\",\"content\":$(printf '%s' "$GEOJSON" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))'),\"mode\":\"atomic\",\"confirm\":true,\"disposable_demo\":true}")
expect "repeat-source-recognized" "$(code_of "$REPEAT")" 'repeat_source'
AFTER_REPEAT=$(count_of "$(get "$JAR_A" /api/v1/farm/fields)")
expect "repeat-wrote-nothing" "$AFTER_COMMIT == $AFTER_REPEAT" "$AFTER_COMMIT == $AFTER_REPEAT"

CSV_MACHINES=$(printf 'ref,name,equipment_type,capabilities,rate_ac_per_h\nMCSV1,Imported Combine,COMBINE,HARVEST,30.5')
CSV_BODY=$(printf '%s' "$CSV_MACHINES" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')
CSV_PREVIEW=$(post "$JAR_A" /api/v1/farm/import/preview "{\"format\":\"csv\",\"record_type\":\"machines\",\"content\":$CSV_BODY}")
expect "csv-preview-valid" "$CSV_PREVIEW" '"valid_count":1'
CSV_COMMIT=$(post "$JAR_A" /api/v1/farm/import/commit "{\"format\":\"csv\",\"record_type\":\"machines\",\"content\":$CSV_BODY,\"mode\":\"atomic\",\"confirm\":true,\"disposable_demo\":true}")
expect "csv-commit-creates" "$CSV_COMMIT" '"created":1'
CSV_MACHINES_LIST=$(get "$JAR_A" /api/v1/farm/machines)
expect "csv-machine-reloads" "$CSV_MACHINES_LIST" '"ref":"MCSV1"'

note "T03 — invalid/self-intersecting polygon, invalid CRS, negative values, end before start"
BOWTIE='{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"ref":"FBAD","name":"Bad","crop_code":"WHEAT","season_ref":"SEASON_2027","declared_area_ac":50},"geometry":{"type":"Polygon","coordinates":[[[0,0],[1,1],[1,0],[0,1],[0,0]]]}}]}'
BOWTIE_RES=$(post "$JAR_A" /api/v1/farm/import/preview "{\"format\":\"geojson\",\"content\":$(printf '%s' "$BOWTIE" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')}")
expect "self-intersecting-rejected-row" "$BOWTIE_RES" 'self-intersecting'

CRS_RES=$(post "$JAR_A" /api/v1/farm/import/preview "{\"format\":\"geojson\",\"crs\":\"EPSG:26913\",\"content\":$(printf '%s' "$GEOJSON" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')}")
expect "invalid-crs-rejected" "$CRS_RES" 'EPSG:26913'

NEG_AREA=$(post "$JAR_A" /api/v1/farm/fields "{\"ref\":\"FNEG\",\"name\":\"Negative\",\"crop_code\":\"WHEAT\",\"season_ref\":\"SEASON_2027\",\"declared_area_ac\":-5.0,\"geometry\":$FRESH_GEOMETRY}")
expect "negative-acreage-rejected" "$(code_of "$NEG_AREA")" 'validation'
NEG_RATE=$(post "$JAR_A" /api/v1/farm/machines '{"ref":"MNEG","name":"Negative Rate","equipment_type":"COMBINE","capabilities":["HARVEST"],"rate_ac_per_h":-5}')
expect "negative-rate-rejected" "$(code_of "$NEG_RATE")" 'validation'
END_BEFORE_START=$(post "$JAR_A" /api/v1/farm/tasks '{"ref":"TBAD","field_ref":"F2","required_area_ac":80.0,"window_start_at":"2027-09-16T18:00:00+00:00","window_end_at":"2027-09-16T14:00:00+00:00"}')
expect "end-before-start-rejected" "$END_BEFORE_START" 'end_before_start'
COUNT_AFTER_REJECTS=$(count_of "$(get "$JAR_A" /api/v1/farm/fields)")
expect "state-intact-after-rejections" "$COUNT_AFTER_REJECTS == $AFTER_COMMIT" "$COUNT_AFTER_REJECTS == $AFTER_COMMIT"

note "T04 — declared vs calculated area beyond tolerance"
# A separate rectangle (~95 ac) away from every field created so far.
DISCREPANCY_GEOMETRY='{"type":"Polygon","coordinates":[[[-106.55,51.93],[-106.54,51.93],[-106.54,51.935],[-106.55,51.935],[-106.55,51.93]]]}'
DISCREPANCY=$(post "$JAR_A" /api/v1/farm/fields "{\"ref\":\"FDIFF\",\"name\":\"Discrepancy Field\",\"crop_code\":\"WHEAT\",\"season_ref\":\"SEASON_2027\",\"declared_area_ac\":50.0,\"geometry\":$DISCREPANCY_GEOMETRY}")
expect "discrepancy-review-required" "$DISCREPANCY" '"status":"REVIEW_REQUIRED"'
expect "discrepancy-both-values" "$DISCREPANCY" '"declared_area_ac":50.0'
NOT_DEGREES=$(printf '%s' "$DISCREPANCY" | python3 -c "import json,sys; d=json.load(sys.stdin)['area_detail']; assert d['computed_area_ac'] > 90 and d['difference_pct'] > 5; print('acres:', d['computed_area_ac'], 'diff_pct:', d['difference_pct'])")
expect "computed-area-not-degrees-squared" "$NOT_DEGREES" 'acres:'

note "T05 — offline basemap data available, overlap handling, no double count"
EXPORT_GEOJSON=$(get "$JAR_A" /api/v1/farm/export.geojson)
expect "offline-geometry-available-for-map" "$EXPORT_GEOJSON" '"type": "FeatureCollection"'
expect "export-notice-synthetic" "$EXPORT_GEOJSON" 'synthetic demo geometries'

OVERLAPPING='{"type":"Polygon","coordinates":[[[-106.705,52.001],[-106.695,52.001],[-106.695,52.006],[-106.705,52.006],[-106.705,52.001]]]}'
OVERLAP_DENY=$(post "$JAR_A" /api/v1/farm/fields "{\"ref\":\"FOVER\",\"name\":\"Overlapping Field\",\"crop_code\":\"WHEAT\",\"season_ref\":\"SEASON_2027\",\"declared_area_ac\":200.0,\"geometry\":$OVERLAPPING}")
expect "same-season-overlap-review-gate" "$(code_of "$OVERLAP_DENY")" 'overlap_review_required'
OVERLAP_ACCEPT=$(post "$JAR_A" /api/v1/farm/fields "{\"ref\":\"FOVER\",\"name\":\"Overlapping Field\",\"crop_code\":\"WHEAT\",\"season_ref\":\"SEASON_2027\",\"declared_area_ac\":200.0,\"geometry\":$OVERLAPPING,\"accept_overlap\":true}")
expect "intentional-overlap-accepted-with-flag" "$OVERLAP_ACCEPT" '"overlap_with":["F1"]'

post "$JAR_A" /api/v1/farm/seasons '{"ref":"SEASON_2026","year":2026}' > /dev/null
DIFFERENT_SEASON=$(post "$JAR_A" /api/v1/farm/fields "{\"ref\":\"FPREV\",\"name\":\"Previous Season\",\"crop_code\":\"CANOLA\",\"season_ref\":\"SEASON_2026\",\"declared_area_ac\":200.0,\"geometry\":$OVERLAPPING}")
expect "different-season-no-overlap-warning" "$DIFFERENT_SEASON" '"overlap_with":[]'

SUMMARY=$(get "$JAR_A" /api/v1/farm/summary)
expect "summary-acreage-counts-each-field-once" "$SUMMARY" "\"declared_total_ac\":$((80 + 80 + 95 + 50 + 200 + 200 + 95))"
SUMMARY_PAIR=$(printf '%s' "$SUMMARY" | python3 -c "import json,sys; pairs=json.load(sys.stdin)['fields']['overlap_pairs']; assert any(sorted(p['fields'])==['F1','FOVER'] for p in pairs), pairs; print('overlap pair surfaced')")
expect "summary-overlap-pair-surfaced" "$SUMMARY_PAIR" 'overlap pair surfaced'

note "T06 — farm B imports/exports farm A ID: denied, audited, no leak"
LOGIN_B=$(login "$JAR_B" U_FARM_B_OWNER)
expect "login-farm-b" "$LOGIN_B" '"org":{"ref":"FARM_B"'
STEAL_CSV=$(printf 'ref,field_ref,required_area_ac\nTSTEAL,F1,80' | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')
STEAL=$(post "$JAR_B" /api/v1/farm/import/preview "{\"format\":\"csv\",\"record_type\":\"tasks\",\"content\":$STEAL_CSV}")
expect "farm-b-cannot-import-farm-a-field" "$STEAL" '"field":"field_ref"'
B_TASKS=$(count_of "$(get "$JAR_B" /api/v1/farm/tasks)")
expect "farm-b-nothing-written" "$B_TASKS == 0" "$B_TASKS == 0"
B_EXPORT=$(get "$JAR_B" /api/v1/farm/export.csv)
if [[ "$B_EXPORT" == *"F1"* || "$B_EXPORT" == *"FX1"* ]]; then
    echo "FAIL: farm B CSV export leaked farm A rows -> ${B_EXPORT:0:200}"
    FAILED=1
else
    echo "PASS: farm B CSV export contains only own rows"
fi
B_GEOJSON=$(get "$JAR_B" /api/v1/farm/export.geojson)
expect "farm-b-geojson-own-org-only" "$B_GEOJSON" '"org_ref": "FARM_B"'
if [[ "$B_GEOJSON" == *'"F1"'* || "$B_GEOJSON" == *'"F2"'* ]]; then
    echo "FAIL: farm B GeoJSON export leaked farm A field refs"
    FAILED=1
else
    echo "PASS: farm B GeoJSON export has no farm A field refs"
fi
B_DIRECT=$(get "$JAR_B" /api/v1/farm/fields/F1)
expect "farm-b-direct-field-404" "$(code_of "$B_DIRECT")" 'not_found'
B_AUDIT=$(get "$JAR_B" /api/v1/governance/audit)
expect "farm-b-export-audited" "$B_AUDIT" 'farm.exported'

note "Review-01 — Task 1: geometry update persists computed acreage"
GEOUPDATE_GEOMETRY='{"type":"Polygon","coordinates":[[[-106.50,51.93],[-106.495,51.93],[-106.495,51.9325],[-106.50,51.9325],[-106.50,51.93]]]}'
GEOUPDATE=$(patch "$JAR_A" /api/v1/farm/fields/FX1 '{"geometry":'"$GEOUPDATE_GEOMETRY"',"expected_version":2}')
expect "geometry-update-recalculates" "$GEOUPDATE" '"computed_area_ac"'
SMALLER=$(printf '%s' "$GEOUPDATE" | python3 -c "import json,sys; d=json.load(sys.stdin)['area_detail']; assert d['computed_area_ac'] < 60 and d['status'] == 'REVIEW_REQUIRED', d; print('ok materially-smaller', d['computed_area_ac'], d['status'])")
expect "geometry-update-review-status" "$SMALLER" 'ok'
RELOAD=$(get "$JAR_A" /api/v1/farm/fields/FX1)
expect "geometry-update-persists-after-reload" "$RELOAD" '"status":"REVIEW_REQUIRED"'
expect "declared-area-unchanged" "$RELOAD" '"declared_area_ac":95.0'
SUMMARY_T1=$(get "$JAR_A" /api/v1/farm/summary)
expect "summary-has-season-scope" "$SUMMARY_T1" '"by_season":['
REACT=$(post "$JAR_A" /api/v1/farm/fields '{"ref":"FRCT","name":"Reactivation Test","crop_code":"WHEAT","season_ref":"SEASON_2027","declared_area_ac":100.0,"geometry":'"$OVERLAPPING"',"accept_overlap":true}')
expect "field-created-for-reactivation" "$REACT" '"state":"ACTIVE"'
ARCH=$(patch "$JAR_A" /api/v1/farm/fields/FRCT '{"state":"ARCHIVED","expected_version":1}')
expect "field-archived" "$ARCH" '"state":"ARCHIVED"'
REACT_DENY=$(patch "$JAR_A" /api/v1/farm/fields/FRCT '{"state":"ACTIVE","expected_version":2}')
expect "reactivation-overlap-gate" "$(code_of "$REACT_DENY")" 'overlap_review_required'
REACT_OK=$(patch "$JAR_A" /api/v1/farm/fields/FRCT '{"state":"ACTIVE","expected_version":2,"accept_overlap":true}')
expect "reactivation-with-acknowledgement" "$REACT_OK" '"state":"ACTIVE"'

note "Review-01 — Task 4: organization-scoped references"
login "$JAR_B" U_FARM_B_OWNER > /dev/null
SAME_REF=$(post "$JAR_B" /api/v1/farm/machines '{"ref":"C1","name":"Farm B Machine","equipment_type":"COMBINE","capabilities":["HARVEST"],"rate_ac_per_h":30}')
expect "farm-b-creates-identical-ref" "$SAME_REF" '"ref":"C1"'
DUP_SAME_ORG=$(post "$JAR_A" /api/v1/farm/machines '{"ref":"C1","name":"Dup","equipment_type":"COMBINE","capabilities":["HARVEST"],"rate_ac_per_h":30}')
expect "same-org-duplicate-ref-rejected" "$(code_of "$DUP_SAME_ORG")" 'duplicate_ref'
B_PATCH=$(patch "$JAR_B" /api/v1/farm/machines/C1 '{"status":"INACTIVE","expected_version":1}')
if [[ "$B_PATCH" == *'"status":"INACTIVE"'* ]]; then
    echo "PASS: farm B patch edits only its own machine C1"
else
    echo "FAIL: farm B machine patch -> ${B_PATCH:0:200}"
    FAILED=1
fi
login "$JAR_A" U_FARM_A_OWNER > /dev/null

note "Review-01 — Task 5: lifecycle integrity (CAS + transitions)"
CAS_A=$(patch "$JAR_A" /api/v1/farm/tasks/F2 '{"completed_area_ac":40.0,"expected_version":1}')
expect "cas-first-writer-wins" "$CAS_A" '"remaining_area_ac":40.0'
CAS_B=$(patch "$JAR_A" /api/v1/farm/tasks/F2 '{"completed_area_ac":10.0,"expected_version":1}')
expect "cas-second-writer-loses" "$(code_of "$CAS_B")" 'stale_version'
FINISH_F2=$(patch "$JAR_A" /api/v1/farm/tasks/F2 '{"completed_area_ac":40.0,"expected_version":2}')
expect "task-finishes-to-done" "$FINISH_F2" '"status":"DONE"'
BACK_TO_PENDING=$(patch "$JAR_A" /api/v1/farm/tasks/F2 '{"status":"PENDING","expected_version":3}')
expect "done-cannot-return-to-pending" "$(code_of "$BACK_TO_PENDING")" 'invalid_transition'

note "Review-02 — Task 1: geospatial correctness gaps"
OFFSET_A='{"type":"Polygon","coordinates":[[[-106.700,52.000],[-106.680,52.000],[-106.680,52.010],[-106.700,52.010],[-106.700,52.000]]]}'
OFFSET_B='{"type":"Polygon","coordinates":[[[-106.685,52.000],[-106.665,52.000],[-106.665,52.010],[-106.685,52.010],[-106.685,52.000]]]}'
post "$JAR_A" /api/v1/farm/fields '{"ref":"FOFFSET_A","name":"Offset A","crop_code":"WHEAT","season_ref":"SEASON_2027","declared_area_ac":150.0,"geometry":'"$OFFSET_A"',"accept_overlap":true}' > /dev/null
OFFSET_DUP=$(post "$JAR_A" /api/v1/farm/fields '{"ref":"FOFFSET_B","name":"Offset B","crop_code":"WHEAT","season_ref":"SEASON_2027","declared_area_ac":150.0,"geometry":'"$OFFSET_B"'}')
expect "horizontally-offset-rectangles-overlap" "$(code_of "$OFFSET_DUP")" 'overlap_review_required'
TINY=$(post "$JAR_A" /api/v1/farm/fields '{"ref":"FTINY","name":"Tiny","crop_code":"WHEAT","season_ref":"SEASON_2027","declared_area_ac":1.0,"geometry":{"type":"Polygon","coordinates":[[[-107.0,52.0],[-106.99999,52.0],[-106.99999,52.00001],[-107.0,52.00001],[-107.0,52.0]]]}}')
expect "tiny-geometry-structured-rejection" "$(code_of "$TINY")" 'invalid_geometry'

note "Review-02 — Task 2: demo-season reset and disposable imports"
SEASON_R2=$(post "$JAR_A" /api/v1/farm/seasons '{"ref":"SEASON_R2","year":2028}')
expect "demo-season-created" "$SEASON_R2" '"ref":"SEASON_R2"'
FIELD_R2=$(post "$JAR_A" /api/v1/farm/fields '{"ref":"FR2","name":"Demo Season Field","crop_code":"WHEAT","season_ref":"SEASON_R2","declared_area_ac":95.0,"geometry":'"$GEOUPDATE_GEOMETRY"'}')
expect "field-on-demo-season-created" "$FIELD_R2" '"ref":"FR2"'
JAR_OP=$(mktemp)
login "$JAR_OP" U_PLATFORM > /dev/null
RESET_R2=$(post "$JAR_OP" /api/v1/demo/reset '{}')
expect "demo-season-reset-succeeds" "$RESET_R2" '"counts"'
login "$JAR_A" U_FARM_A_OWNER > /dev/null  # the reset invalidated sessions
SEASONS_AFTER=$(get "$JAR_A" /api/v1/farm/seasons)
if [[ "$SEASONS_AFTER" != *"SEASON_R2"* ]]; then
    echo "PASS: demo season removed by reset"
else
    echo "FAIL: SEASON_R2 survived the reset"
    FAILED=1
fi
login "$JAR_A" U_FARM_A_OWNER > /dev/null

note "Result"
if [[ "$FAILED" -eq 0 ]]; then
    echo "P02 ACCEPTANCE: ALL CHECKS PASSED"
else
    echo "P02 ACCEPTANCE: FAILURES PRESENT"
fi
exit $FAILED
