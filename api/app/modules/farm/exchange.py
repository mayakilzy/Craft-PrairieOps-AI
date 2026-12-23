"""Farm import (CSV/GeoJSON) and authorized exports (P02, FARM-04).

Import contract (phase item 3): documented schemas and units, preview that
writes nothing, explicit per-row errors, atomic batch or clear per-row
results on commit, duplicate-identifier and repeat-source detection, and
rejection of dangerous or unbounded input. No silent repair.
"""

import csv
import hashlib
import io
import json
import uuid

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from pydantic import Field as PydField
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...auth_deps import AuthContext, check_permission, get_auth_context, verify_csrf
from ...clock import utcnow
from ...errors import ApiError
from ...provenance import DEMO_SEED_SOURCE
from ..governance.audit import record_event
from ..system.models import SystemState
from . import geo
from .events import emit_domain_event
from .models import Field, Machine, OperatorResource, Season, StorageTransport, WorkTask
from .router import (
    _field_geometry,
    _field_row,
    _is_demo,
    _overlaps_for_geometry,
    _parse_utc,
    _require_farm_org,
    _season_row,
)

router = APIRouter(prefix="/farm", tags=["farm-import-export"])

MAX_CONTENT_CHARS = 1_000_000
MAX_ROWS = 1_000
MAX_FEATURES = 500

CSV_SCHEMAS: dict[str, dict] = {
    "fields": {
        "required": ["ref", "name", "crop_code", "season_ref", "declared_area_ac"],
        "optional": [],
        "note": "Tabular fields without geometry; import GeoJSON for boundaries.",
    },
    "machines": {
        "required": ["ref", "name", "equipment_type", "capabilities", "rate_ac_per_h"],
        "optional": [],
        "note": "capabilities: ';' separated list; rate unit is acres/hour.",
    },
    "operators": {
        "required": ["ref", "name", "capabilities", "max_scheduled_hours"],
        "optional": [],
        "note": "capabilities: ';' separated; hours limit 0–24.",
    },
    "tasks": {
        "required": ["ref", "field_ref", "required_area_ac"],
        "optional": [
            "operation",
            "window_start_at",
            "window_end_at",
            "required_capability",
            "priority",
        ],
        "note": "areas in acres; windows ISO-8601 UTC.",
    },
}


class ImportPreviewBody(BaseModel):
    format: str
    record_type: str | None = None
    content: str = PydField(min_length=1)
    crs: str | None = None


class ImportCommitBody(ImportPreviewBody):
    mode: str = "atomic"
    confirm: bool = False
    accept_overlaps: bool = False
    # Explicit disposable-import acknowledgment (review-02 Task 2): only
    # imports the caller declares as synthetic demo material are flagged
    # demo (resettable). An import without this flag creates ordinary
    # DERIVED rows that block a demo reset — fail closed: arbitrary or
    # unknown real data is never classified as disposable just because
    # demo mode happens to be enabled.
    disposable_demo: bool = False


class _RowError(Exception):
    def __init__(self, field_name: str, message: str):
        super().__init__(message)
        self.field = field_name
        self.message = message


def _source_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _float_field(
    row: dict,
    key: str,
    *,
    gt: float | None = None,
    le: float | None = None,
    ge: float | None = None,
) -> float:
    try:
        value = float(str(row[key]).strip())
    except (KeyError, ValueError, TypeError):
        raise _RowError(key, f"'{key}' must be a number.") from None
    if value != value or value in (float("inf"), float("-inf")):
        raise _RowError(key, f"'{key}' must be a finite number.")
    if gt is not None and value <= gt:
        raise _RowError(key, f"'{key}' must be greater than {gt}.")
    if ge is not None and value < ge:
        raise _RowError(key, f"'{key}' must be at least {ge}.")
    if le is not None and value > le:
        raise _RowError(key, f"'{key}' must be at most {le}.")
    return value


def _str_field(row: dict, key: str, max_length: int = 200) -> str:
    value = str(row.get(key, "")).strip()
    if not value:
        raise _RowError(key, f"'{key}' is required.")
    if len(value) > max_length:
        raise _RowError(key, f"'{key}' exceeds {max_length} characters.")
    return value


def _csv_rows(content: str) -> list[tuple[int, dict]]:
    reader = csv.DictReader(io.StringIO(content))
    rows = []
    for index, row in enumerate(reader):
        rows.append((index + 2, {k: v for k, v in row.items() if k}))  # +2: header + 1-based
    return rows


def _prepare_field_row(
    session, ctx, row: dict, geometry: dict | None, crs: str | None
) -> tuple[dict, list[str]]:
    """Validate one field row → (prepared, warnings). Raises _RowError."""
    warnings: list[str] = []
    ref = _str_field(row, "ref", 64)
    name = _str_field(row, "name", 200)
    crop_code = _str_field(row, "crop_code", 64)
    season_ref = _str_field(row, "season_ref", 64)
    declared = _float_field(row, "declared_area_ac", ge=geo.MIN_DECLARED_AREA_AC)
    season = _season_row(session, ctx, season_ref)
    if season is None:
        raise _RowError("season_ref", f"Season '{season_ref}' is not visible to your organization.")
    prepared = {
        "kind": "field",
        "ref": ref,
        "name": name,
        "crop_code": crop_code,
        "season": season,
        "declared_area_ac": declared,
        "geometry": None,
        "computed_area_ac": None,
        "area_comparison": "DECLARED_ONLY",
        "overlaps": [],
    }
    if geometry is not None:
        # Import rows report geometry problems per row (field-specific),
        # never as a request-level rejection (P02-T02/T03).
        result = geo.validate_geometry(geometry, crs)
        if not result.valid:
            first = result.errors[0]
            field_name = first.field if first.field.startswith("crs") else "geometry"
            raise _RowError(field_name, "; ".join(e.message for e in result.errors))
        normalized = result.geometry
        comparison = geo.compare_area(declared, result.computed_area_ac)
        if comparison["status"] == "REVIEW_REQUIRED":
            warnings.append(
                f"Computed area {result.computed_area_ac} ac differs from declared "
                f"{declared} ac by {comparison['difference_pct']}% (tolerance "
                f"{comparison['tolerance_pct']}%) — review required."
            )
        overlaps = _overlaps_for_geometry(session, ctx.org.id, season.id, normalized)
        if overlaps:
            warnings.append(f"Boundary overlaps active same-season fields: {', '.join(overlaps)}.")
        prepared.update(
            geometry=normalized,
            computed_area_ac=result.computed_area_ac,
            area_comparison=comparison["status"],
            overlaps=overlaps,
        )
    return prepared, warnings


def _prepare_csv_row(session, ctx, record_type: str, row: dict) -> tuple[dict, list[str]]:
    if record_type == "fields":
        return _prepare_field_row(session, ctx, row, None, None)
    if record_type == "machines":
        capabilities = [
            c.strip() for c in _str_field(row, "capabilities", 500).split(";") if c.strip()
        ]
        if not capabilities:
            raise _RowError("capabilities", "'capabilities' needs at least one entry.")
        rate = _float_field(row, "rate_ac_per_h", gt=0)
        return (
            {
                "kind": "machine",
                "ref": _str_field(row, "ref", 64),
                "name": _str_field(row, "name", 200),
                "equipment_type": _str_field(row, "equipment_type", 64),
                "capabilities": capabilities,
                "rate_ac_per_h": rate,
            },
            [],
        )
    if record_type == "operators":
        capabilities = [
            c.strip() for c in _str_field(row, "capabilities", 500).split(";") if c.strip()
        ]
        if not capabilities:
            raise _RowError("capabilities", "'capabilities' needs at least one entry.")
        hours = _float_field(row, "max_scheduled_hours", gt=0, le=24)
        return (
            {
                "kind": "operator",
                "ref": _str_field(row, "ref", 64),
                "name": _str_field(row, "name", 200),
                "capabilities": capabilities,
                "max_scheduled_hours": hours,
            },
            [],
        )
    if record_type == "tasks":
        field_row = _field_row(session, ctx, _str_field(row, "field_ref", 64))
        if field_row is None:
            raise _RowError(
                "field_ref",
                f"Field '{row.get('field_ref')}' is not one of your fields.",
            )
        # Business parity with the direct API (review-01 Task 3): work is
        # only planned for active fields.
        if field_row[0].state != "ACTIVE":
            raise _RowError("field_ref", f"Field '{field_row[0].ref}' is archived.")
        required = _float_field(row, "required_area_ac", gt=0)
        start = end = None
        for key in ("window_start_at", "window_end_at"):
            if row.get(key):
                try:
                    value = _parse_utc(row[key], key)
                except ApiError:
                    raise _RowError(key, f"'{key}' must be an ISO-8601 UTC datetime.") from None
                if key == "window_start_at":
                    start = value
                else:
                    end = value
        if start and end and end <= start:
            raise _RowError("window_end_at", "Window end must be after start.")
        priority = 1
        if row.get("priority"):
            try:
                priority = int(str(row["priority"]).strip())
                if not 1 <= priority <= 10:
                    raise ValueError
            except ValueError:
                raise _RowError("priority", "'priority' must be an integer 1–10.") from None
        return (
            {
                "kind": "task",
                "ref": _str_field(row, "ref", 64),
                "field": field_row[0],
                "operation": str(row.get("operation") or "HARVEST").strip() or "HARVEST",
                "required_area_ac": required,
                "window_start_at": start,
                "window_end_at": end,
                "required_capability": str(row.get("required_capability") or "HARVEST").strip()
                or "HARVEST",
                "priority": priority,
            },
            [],
        )
    raise _RowError("record_type", f"Unknown record type '{record_type}'.")


def _csv_missing_headers(record_type: str, header_row: list[str]) -> list[str]:
    schema = CSV_SCHEMAS[record_type]
    header = [h.strip() for h in header_row]
    return [c for c in schema["required"] if c not in header]


def _analyze_import(session, ctx: AuthContext, body: ImportPreviewBody) -> dict:
    """Shared parse/validate pass — NO writes (preview contract)."""
    if len(body.content) > MAX_CONTENT_CHARS:
        raise ApiError(
            413,
            "unbounded_input",
            f"Import content exceeds {MAX_CONTENT_CHARS} characters — rejected.",
        )
    valid: list[dict] = []
    invalid: list[dict] = []
    duplicates: list[dict] = []
    warnings: list[dict] = []
    seen_refs: set[str] = set()

    if body.format == "geojson":
        features, issues = geo.parse_geojson_features(body.content)
        if issues:
            invalid.extend(
                {"row": 0, "field": issue.field, "message": issue.message} for issue in issues
            )
            features = []
        if len(features) > MAX_FEATURES:
            raise ApiError(
                413,
                "unbounded_input",
                f"Import exceeds {MAX_FEATURES} features — rejected.",
            )
        crs = body.crs
        if crs is None:
            # Legacy GeoJSON "crs" member, honored when the request omits it.
            # Malformed CRS structures degrade to a row error, never a 500.
            try:
                document = json.loads(body.content)
            except (ValueError, TypeError):
                document = None
            if isinstance(document, dict):
                crs_member = document.get("crs")
                if isinstance(crs_member, dict):
                    props = crs_member.get("properties")
                    if isinstance(props, dict) and isinstance(props.get("name"), str):
                        crs = props["name"]
                    else:
                        crs = "__MALFORMED__"
        for index, feature in enumerate(features):
            row_no = index + 1
            properties = dict(feature["properties"])
            try:
                prepared, row_warnings = _prepare_field_row(
                    session, ctx, properties, feature["geometry"], crs
                )
            except _RowError as exc:
                invalid.append({"row": row_no, "field": exc.field, "message": exc.message})
                continue
            if prepared["ref"] in seen_refs:
                duplicates.append(
                    {
                        "row": row_no,
                        "ref": prepared["ref"],
                        "reason": "duplicate_ref_in_import",
                    }
                )
                continue
            seen_refs.add(prepared["ref"])
            for message in row_warnings:
                warnings.append({"row": row_no, "ref": prepared["ref"], "message": message})
            valid.append(prepared)
    elif body.format == "csv":
        record_type = body.record_type
        if record_type not in CSV_SCHEMAS:
            raise ApiError(
                422,
                "validation",
                f"record_type must be one of {sorted(CSV_SCHEMAS)} for CSV import.",
                details={"record_type": record_type},
            )
        reader = csv.reader(io.StringIO(body.content))
        try:
            header = next(reader)
        except StopIteration:
            raise ApiError(422, "validation", "CSV content is empty.") from None
        missing = _csv_missing_headers(record_type, header)
        if missing:
            raise ApiError(
                422,
                "validation",
                f"CSV header is missing required columns: {missing}. "
                f"Schema for '{record_type}': {CSV_SCHEMAS[record_type]['required']} "
                f"(optional: {CSV_SCHEMAS[record_type]['optional']}).",
                details={"missing": missing},
            )
        rows = [r for r in reader if any(cell.strip() for cell in r)]
        if len(rows) > MAX_ROWS:
            raise ApiError(413, "unbounded_input", f"Import exceeds {MAX_ROWS} rows — rejected.")
        for index, raw in enumerate(rows):
            row_no = index + 2
            if len(raw) != len(header):
                invalid.append(
                    {
                        "row": row_no,
                        "field": "row",
                        "message": f"Expected {len(header)} columns, found {len(raw)}.",
                    }
                )
                continue
            row = {header[i].strip(): raw[i].strip() for i in range(len(header))}
            try:
                prepared, row_warnings = _prepare_csv_row(session, ctx, record_type, row)
            except _RowError as exc:
                invalid.append({"row": row_no, "field": exc.field, "message": exc.message})
                continue
            if prepared["ref"] in seen_refs:
                duplicates.append(
                    {
                        "row": row_no,
                        "ref": prepared["ref"],
                        "reason": "duplicate_ref_in_import",
                    }
                )
                continue
            seen_refs.add(prepared["ref"])
            for message in row_warnings:
                warnings.append({"row": row_no, "ref": prepared["ref"], "message": message})
            valid.append(prepared)
    else:
        raise ApiError(
            422,
            "validation",
            "format must be 'geojson' or 'csv'.",
            details={"format": body.format},
        )

    # Duplicate identifiers against EXISTING records are flagged per row —
    # scoped to the owning organization, so another tenant's identical ref
    # has no effect here (review-01 Task 4).
    duplicate_existing: list[dict] = []
    for prepared in valid:
        ref = prepared["ref"]
        if prepared["kind"] == "field":
            exists = session.scalar(
                select(Field).where(Field.ref == ref, Field.owner_org_id == ctx.org.id)
            )
        elif prepared["kind"] == "machine":
            exists = session.scalar(
                select(Machine).where(Machine.ref == ref, Machine.org_id == ctx.org.id)
            )
        elif prepared["kind"] == "operator":
            exists = session.scalar(
                select(OperatorResource).where(
                    OperatorResource.ref == ref, OperatorResource.org_id == ctx.org.id
                )
            )
        else:
            exists = session.scalar(
                select(WorkTask).where(WorkTask.ref == ref, WorkTask.org_id == ctx.org.id)
            )
        if exists is not None:
            duplicate_existing.append({"row": None, "ref": ref, "reason": "duplicate_ref_exists"})

    # Same-batch overlaps (review-01 Task 3): two new fields in ONE import
    # that overlap each other in the same season are detected here, not only
    # against already-persisted fields. Same review policy as everywhere.
    batch_overlap_refs: set[str] = set()
    fields_in_batch = [p for p in valid if p["kind"] == "field" and p.get("geometry")]
    for i, a in enumerate(fields_in_batch):
        for b in fields_in_batch[i + 1 :]:
            if a["season"].id != b["season"].id:
                continue
            if geo.geometries_overlap(a["geometry"], b["geometry"]):
                batch_overlap_refs.update({a["ref"], b["ref"]})
                warnings.append(
                    {
                        "row": None,
                        "ref": f"{a['ref']}+{b['ref']}",
                        "message": "Two fields inside this import overlap in the same season; "
                        "committing requires the overlap acknowledgement.",
                    }
                )
    for prepared in valid:
        if prepared["ref"] in batch_overlap_refs:
            prepared["overlaps"] = sorted(
                set(prepared.get("overlaps", [])) | (batch_overlap_refs - {prepared["ref"]})
            )
    return {
        "source_hash": _source_hash(body.content),
        "parsed": len(valid) + len(invalid) + len(duplicates),
        "valid": valid,
        "invalid": invalid,
        "duplicates": duplicate_existing + duplicates,
        "batch_overlap_refs": sorted(batch_overlap_refs),
        "warnings": warnings,
        "record_type": body.record_type or ("fields" if body.format == "geojson" else None),
    }


def _write_row(session, ctx: AuthContext, prepared: dict, demo: bool = False) -> str:
    """Insert one prepared row inside the caller's transaction."""
    kind = prepared["kind"]
    if kind == "field":
        field = Field(
            id=str(uuid.uuid4()),
            ref=prepared["ref"],
            owner_org_id=ctx.org.id,
            season_id=prepared["season"].id,
            name=prepared["name"],
            crop_code=prepared["crop_code"],
            declared_area_ac=prepared["declared_area_ac"],
            area_source="IMPORTED_DECLARED",
            computed_area_ac=prepared["computed_area_ac"],
            area_comparison=prepared["area_comparison"],
            state="ACTIVE",
            state_version=1,
            # Geometry-free CSV fields store an empty string — read back
            # as geometry: None everywhere (review-01 Task 3).
            geometry_json=json.dumps(prepared["geometry"]) if prepared["geometry"] else "",
            region_id=prepared["season"].region_id,
            origin="DERIVED",
            source_ref="import",
            demo=demo,
        )
        session.add(field)
        event_type, resource_type = "farm.field.created", "field"
        payload = {"via": "import", "area_status": prepared["area_comparison"]}
        ref = prepared["ref"]
    elif kind == "machine":
        session.add(
            Machine(
                id=str(uuid.uuid4()),
                org_id=ctx.org.id,
                ref=prepared["ref"],
                name=prepared["name"],
                equipment_type=prepared["equipment_type"],
                capabilities_json=json.dumps(prepared["capabilities"]),
                rate_ac_per_h=prepared["rate_ac_per_h"],
                origin="DERIVED",
                source_ref="import",
                demo=demo,
            )
        )
        event_type, resource_type = "farm.resource.created", "machine"
        payload = {"via": "import"}
        ref = prepared["ref"]
    elif kind == "operator":
        session.add(
            OperatorResource(
                id=str(uuid.uuid4()),
                org_id=ctx.org.id,
                ref=prepared["ref"],
                name=prepared["name"],
                capabilities_json=json.dumps(prepared["capabilities"]),
                max_scheduled_hours=prepared["max_scheduled_hours"],
                origin="DERIVED",
                source_ref="import",
                demo=demo,
            )
        )
        event_type, resource_type = "farm.resource.created", "operator"
        payload = {"via": "import"}
        ref = prepared["ref"]
    else:
        session.add(
            WorkTask(
                id=str(uuid.uuid4()),
                org_id=ctx.org.id,
                field_id=prepared["field"].id,
                ref=prepared["ref"],
                operation=prepared["operation"],
                required_area_ac=prepared["required_area_ac"],
                remaining_area_ac=prepared["required_area_ac"],
                window_start_at=prepared["window_start_at"],
                window_end_at=prepared["window_end_at"],
                required_capability=prepared["required_capability"],
                priority=prepared["priority"],
                origin="DERIVED",
                source_ref="import",
                demo=demo,
            )
        )
        event_type, resource_type = "farm.task.created", "task"
        payload = {"via": "import"}
        ref = prepared["ref"]
    emit_domain_event(
        session,
        org_id=ctx.org.id,
        event_type=event_type,
        resource_type=resource_type,
        resource_ref=ref,
        payload=payload,
    )
    return ref


def _import_record_key(ctx: AuthContext, source_hash: str) -> str:
    return f"farm_import:{ctx.org.ref}:{source_hash}"


@router.post("/import/preview")
def import_preview(
    body: ImportPreviewBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    """Parse and validate WITHOUT writes (P02-T02: preview writes zero)."""
    _require_farm_org(ctx)
    check_permission(ctx, "farm.read")
    factory = request.app.state.session_factory
    with factory() as session:
        analysis = _analyze_import(session, ctx, body)
        # Repeat-source recognition without writes:
        marker = session.get(SystemState, _import_record_key(ctx, analysis["source_hash"]))
        analysis["repeat_source"] = marker is not None
        if marker is not None:
            analysis["repeat_source_detail"] = json.loads(marker.value_json)
    return {
        "source_hash": analysis["source_hash"],
        "parsed": analysis["parsed"],
        "valid_count": len(analysis["valid"]),
        "invalid": analysis["invalid"],
        "duplicates": analysis["duplicates"],
        "warnings": analysis["warnings"],
        "repeat_source": analysis["repeat_source"],
        "record_type": analysis["record_type"],
        "writes": 0,
        "notice": "Preview writes nothing. Commit with mode atomic|per_row and confirm=true.",
    }


@router.post("/import/commit")
def import_commit(
    body: ImportCommitBody,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    _require_farm_org(ctx)
    check_permission(ctx, "farm.manage")
    if body.mode not in ("atomic", "per_row"):
        raise ApiError(
            422, "validation", "mode must be 'atomic' or 'per_row'.", details={"mode": body.mode}
        )
    if not body.confirm:
        raise ApiError(
            422,
            "confirmation_required",
            "Import commit requires confirm=true after reviewing the preview.",
        )
    if body.disposable_demo and not _is_demo(request):
        # Fail closed (pre-merge maintenance): the disposable acknowledgment
        # is only meaningful inside an explicitly enabled demo environment —
        # outside one it must not silently mark records as resettable.
        raise ApiError(
            400,
            "demo_mode_required",
            "disposable_demo requires an explicitly enabled demo environment; "
            "this application is not running in demo mode.",
        )
    factory = request.app.state.session_factory
    with factory() as session:
        analysis = _analyze_import(session, ctx, body)
        source_key = _import_record_key(ctx, analysis["source_hash"])
        # Repeat source (same content committed before) is recognized and
        # refused — re-importing the identical file must not double-write.
        marker = session.get(SystemState, source_key)
        if marker is not None:
            previous = json.loads(marker.value_json)
            raise ApiError(
                409,
                "repeat_source",
                "This exact import content was already committed "
                f"({previous['created']} rows on {previous['committed_at']}).",
                details={"previous": previous},
            )
        if body.mode == "atomic":
            if analysis["invalid"] or analysis["duplicates"]:
                raise ApiError(
                    422,
                    "import_invalid",
                    "Atomic import refused: invalid or duplicate rows present; "
                    "nothing was written.",
                    details={
                        "invalid": analysis["invalid"],
                        "duplicates": analysis["duplicates"],
                    },
                )
            overlapping = [p for p in analysis["valid"] if p.get("overlaps")]
            if overlapping and not body.accept_overlaps:
                raise ApiError(
                    409,
                    "overlap_review_required",
                    "Import contains same-season overlapping boundaries: "
                    f"{[p['ref'] for p in overlapping]}. Confirm intentional overlap to proceed.",
                    details={"overlaps": [p["ref"] for p in overlapping]},
                )
            created = [
                _write_row(session, ctx, prepared, body.disposable_demo)
                for prepared in analysis["valid"]
            ]
            result_rows = [{"ref": ref, "result": "created"} for ref in created]
            written = len(created)
        else:
            written = 0
            result_rows = []
            duplicate_refs = {d["ref"] for d in analysis["duplicates"]}
            for prepared in analysis["valid"]:
                if prepared["ref"] in duplicate_refs:
                    result_rows.append({"ref": prepared["ref"], "result": "skipped_duplicate"})
                    continue
                if prepared.get("overlaps") and not body.accept_overlaps:
                    result_rows.append({"ref": prepared["ref"], "result": "skipped_overlap_review"})
                    continue
                _write_row(session, ctx, prepared, body.disposable_demo)
                result_rows.append({"ref": prepared["ref"], "result": "created"})
                written += 1
        session.add(
            SystemState(
                key=source_key,
                value_json=json.dumps(
                    {
                        "created": written,
                        "committed_at": utcnow().isoformat(),
                        "mode": body.mode,
                        "record_type": analysis["record_type"],
                    }
                ),
            )
        )
        record_event(
            session,
            action="farm.imported",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="farm_import",
            target_ref=ctx.org.ref,
            details={
                "created": written,
                "mode": body.mode,
                "record_type": analysis["record_type"],
                "source_hash": analysis["source_hash"],
            },
        )
        try:
            session.commit()
        except IntegrityError:
            # A concurrent writer created the same (org, ref) first — the
            # database boundary decided the race (review-01 Task 4).
            session.rollback()
            raise ApiError(
                409,
                "import_conflict",
                "A record in this import was created concurrently; nothing was "
                "written. Re-run the preview and retry.",
                details={"source_hash": analysis["source_hash"]},
            ) from None
    return {
        "created": written,
        "rows": result_rows,
        "invalid": analysis["invalid"],
        "duplicates": analysis["duplicates"],
        "warnings": analysis["warnings"],
        "source_hash": analysis["source_hash"],
    }


# ---------------------------------------------------------------------------
# Exports (authorized, with source and units)
# ---------------------------------------------------------------------------


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: object) -> object:
    """Neutralize spreadsheet formula injection in user-controlled text
    cells (review-01 Task 3): a leading =, +, -, @, tab or CR is prefixed
    with a single quote, per the OWASP CSV injection guidance. Numbers and
    non-suspicious text pass through unchanged."""
    if not isinstance(value, str) or not value:
        return value
    if value[0] in _FORMULA_PREFIXES:
        return "'" + value
    return value


def _csv_response(content: io.StringIO, filename: str) -> Response:
    return Response(
        content=content.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export.csv")
def export_fields(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
):
    """CSV export of the active org's fields only (audited; P01 behavior
    preserved, extended with the P02 area comparison columns)."""
    _require_farm_org(ctx)
    check_permission(ctx, "farm.export")
    factory = request.app.state.session_factory
    with factory() as session:
        rows = session.execute(
            select(Field, Season)
            .join(Season, Season.id == Field.season_id)
            .where(Field.owner_org_id == ctx.org.id)
            .order_by(Field.ref)
        ).all()
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "ref",
                "name",
                "crop",
                "declared_area_ac",
                "season_ref",
                "computed_area_ac",
                "area_comparison",
                "state",
                "area_unit",
                "source",
            ]
        )
        for field, season in rows:
            writer.writerow(
                [
                    _csv_safe(field.ref),
                    _csv_safe(field.name),
                    _csv_safe(field.crop_code),
                    float(field.declared_area_ac),
                    season.ref,
                    float(field.computed_area_ac) if field.computed_area_ac is not None else "",
                    field.area_comparison,
                    field.state,
                    "ac",
                    # Accurate provenance: fixture rows carry their fixture
                    # source; user-entered and imported rows carry theirs.
                    field.source_ref or DEMO_SEED_SOURCE,
                ]
            )
        record_event(
            session,
            action="farm.exported",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="farm_export",
            target_ref=ctx.org.ref,
            details={"row_count": len(rows), "format": "csv"},
        )
        session.commit()
    return _csv_response(buffer, f"fields_{ctx.org.ref}.csv")


@router.get("/export.geojson")
def export_fields_geojson(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
):
    """GeoJSON export of the active org's field boundaries with provenance
    and units (audited)."""
    _require_farm_org(ctx)
    check_permission(ctx, "farm.export")
    factory = request.app.state.session_factory
    with factory() as session:
        rows = list(
            session.scalars(
                select(Field).where(Field.owner_org_id == ctx.org.id).order_by(Field.ref)
            )
        )
        features = []
        for field in rows:
            features.append(
                {
                    "type": "Feature",
                    "properties": {
                        "ref": field.ref,
                        "name": field.name,
                        "crop": field.crop_code,
                        "declared_area_ac": float(field.declared_area_ac),
                        "computed_area_ac": float(field.computed_area_ac)
                        if field.computed_area_ac is not None
                        else None,
                        "area_comparison": field.area_comparison,
                        "state": field.state,
                        "area_unit": "ac",
                        "origin": field.origin,
                        "source": field.source_ref or DEMO_SEED_SOURCE,
                    },
                    # null (not an empty object) for geometry-free fields.
                    "geometry": _field_geometry(field),
                }
            )
        record_event(
            session,
            action="farm.exported",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="farm_export",
            target_ref=ctx.org.ref,
            details={"row_count": len(features), "format": "geojson"},
        )
        session.commit()
    payload = {
        "type": "FeatureCollection",
        "features": features,
        "meta": {
            "org_ref": ctx.org.ref,
            "count": len(features),
            "source": DEMO_SEED_SOURCE,
            "notice": "Boundaries are synthetic demo geometries (EPSG:4326).",
        },
    }
    return Response(
        content=json.dumps(payload, sort_keys=True),
        media_type="application/geo+json",
        headers={"Content-Disposition": f'attachment; filename="fields_{ctx.org.ref}.geojson"'},
    )


@router.get("/resources/export.csv")
def export_resources(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    record_type: str = "machines",
):
    """CSV export of the active org's machines, operators, tasks or storage —
    explicit units in every header (audited)."""
    _require_farm_org(ctx)
    check_permission(ctx, "farm.export")
    factory = request.app.state.session_factory
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    with factory() as session:
        if record_type == "machines":
            writer.writerow(
                [
                    "ref",
                    "name",
                    "equipment_type",
                    "capabilities",
                    "rate_ac_per_h",
                    "rate_unit",
                    "status",
                    "origin",
                    "source",
                ]
            )
            rows = list(
                session.scalars(
                    select(Machine).where(Machine.org_id == ctx.org.id).order_by(Machine.ref)
                )
            )
            for m in rows:
                writer.writerow(
                    [
                        _csv_safe(m.ref),
                        _csv_safe(m.name),
                        _csv_safe(m.equipment_type),
                        _csv_safe(";".join(json.loads(m.capabilities_json))),
                        float(m.rate_ac_per_h),
                        m.rate_unit,
                        m.status,
                        m.origin,
                        m.source_ref or DEMO_SEED_SOURCE,
                    ]
                )
        elif record_type == "operators":
            writer.writerow(
                ["ref", "name", "capabilities", "max_scheduled_hours", "hours_unit", "status"]
            )
            rows = list(
                session.scalars(
                    select(OperatorResource)
                    .where(OperatorResource.org_id == ctx.org.id)
                    .order_by(OperatorResource.ref)
                )
            )
            for o in rows:
                writer.writerow(
                    [
                        _csv_safe(o.ref),
                        _csv_safe(o.name),
                        _csv_safe(";".join(json.loads(o.capabilities_json))),
                        float(o.max_scheduled_hours),
                        "h",
                        o.status,
                    ]
                )
        elif record_type == "tasks":
            writer.writerow(
                [
                    "ref",
                    "field_ref",
                    "operation",
                    "required_area_ac",
                    "remaining_area_ac",
                    "area_unit",
                    "status",
                    "priority",
                ]
            )
            rows = list(
                session.scalars(
                    select(WorkTask).where(WorkTask.org_id == ctx.org.id).order_by(WorkTask.ref)
                )
            )
            for t in rows:
                field = session.get(Field, t.field_id)
                writer.writerow(
                    [
                        _csv_safe(t.ref),
                        _csv_safe(field.ref) if field else "",
                        _csv_safe(t.operation),
                        float(t.required_area_ac),
                        float(t.remaining_area_ac),
                        "ac",
                        t.status,
                        t.priority,
                    ]
                )
        elif record_type == "storage":
            writer.writerow(["ref", "kind", "name", "capacity_tonnes", "capacity_unit", "status"])
            rows = list(
                session.scalars(
                    select(StorageTransport)
                    .where(StorageTransport.org_id == ctx.org.id)
                    .order_by(StorageTransport.ref)
                )
            )
            for s in rows:
                writer.writerow(
                    [
                        _csv_safe(s.ref),
                        s.kind,
                        _csv_safe(s.name),
                        float(s.capacity_tonnes),
                        "t",
                        s.status,
                    ]
                )
        else:
            raise ApiError(
                422,
                "validation",
                "record_type must be machines, operators, tasks or storage.",
                details={"record_type": record_type},
            )
        record_event(
            session,
            action="farm.exported",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="farm_export",
            target_ref=ctx.org.ref,
            details={"row_count": len(rows), "format": "csv", "record_type": record_type},
        )
        session.commit()
    return _csv_response(buffer, f"{record_type}_{ctx.org.ref}.csv")
