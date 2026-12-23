"""Pure-Python geospatial engine for the farm digital twin (P02).

ENGINES.md §1: validate GeoJSON Polygon/MultiPolygon geometry (type, finite
coordinates, closed rings, no self-intersection, positive area, supported
CRS), compute area with a geodesic method — never degrees squared — and
detect overlaps between active same-season fields. No external spatial
library: the demo stays offline and deterministic, and the algorithms here
are plain vector math that is directly unit-testable.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# WGS84 authalic mean radius (meters) — the same constant turf.js uses for
# its spherical area formula, documented for reproducibility.
_EARTH_RADIUS_M = 6378137.0
_SQ_METERS_PER_ACRE = 4046.8564224  # 1 ac = 0.40468564224 ha (CONTRACTS §1)

# CRS identifiers accepted for GeoJSON input. GeoJSON (RFC 7946) is WGS84;
# the legacy "crs" member and the OGC URN spelling are recognized for
# practical importer input.
SUPPORTED_CRS = {"EPSG:4326", "URN:OGC:DEF:CRS:OGC:1.3:CRS84", "WGS84"}
DEFAULT_CRS = "EPSG:4326"

# Default tolerance for declared-vs-computed area comparison (ENGINES §1:
# "documented sensible tolerance (demo default 5%)").
DEFAULT_AREA_TOLERANCE_PCT = 5.0

MAX_POINTS_PER_RING = 5000
MAX_POLYGONS_PER_FEATURE = 64
# Reasonable extent: a boundary spanning more than this many degrees in
# lon or lat is not a field (a ~550 km box at Prairie latitudes) — rejected
# as malformed input long before any area math runs.
MAX_BBOX_SPAN_DEG = 5.0
# Persistence precision: acreage columns store Numeric(10, 2), so both the
# computed geometry area and the declared acreage must be at least 0.01 ac
# — anything smaller would persist as 0 and break area comparisons. Tiny
# geometries are rejected with a structured error (review-02 case 4);
# declared values below the minimum are rejected at the API and import
# boundary (pre-merge maintenance, P02 approval Step 1).
MIN_COMPUTED_AREA_AC = 0.01
MIN_DECLARED_AREA_AC = 0.01


@dataclass
class GeoIssue:
    """One field-specific geometry problem (reported per field, never a blob)."""

    field: str
    message: str


@dataclass
class GeometryResult:
    """Validated, normalized geometry with derived values."""

    valid: bool
    errors: list[GeoIssue] = field(default_factory=list)
    geometry: dict | None = None  # normalized GeoJSON (Polygon/MultiPolygon)
    computed_area_ac: float | None = None
    bbox: list[float] | None = None  # [min_lon, min_lat, max_lon, max_lat]
    centroid: list[float] | None = None  # [lon, lat]

    @property
    def first_error(self) -> str:
        return self.errors[0].message if self.errors else ""


def _error(result: GeometryResult, field_name: str, message: str) -> None:
    result.errors.append(GeoIssue(field=field_name, message=message))


def _ring_area_signed_m2(ring: list[list[float]]) -> float:
    """Spherical polygon area in m² after turf-style planar projection.

    turf.js's ringArea: each edge contributes (λ2−λ1)·(2+sin φ1+sin φ2) in
    radians, scaled by R²/2. Exact for small edges, geodesic-quality for
    demo field sizes, and never degrees squared.
    """
    total = 0.0
    count = len(ring)
    if count < 3:
        return 0.0
    for i in range(count):
        lon1, lat1 = ring[i][0], ring[i][1]
        lon2, lat2 = ring[(i + 1) % count][0], ring[(i + 1) % count][1]
        total += math.radians(lon2 - lon1) * (
            2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2))
        )
    return abs(total) * 0.5 * _EARTH_RADIUS_M * _EARTH_RADIUS_M


def _segments_intersect(p1, p2, p3, p4) -> bool:
    """2D proper/improper segment intersection (used for self-intersection)."""

    def _orient(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(v) < 1e-15:
            return 0
        return 1 if v > 0 else -1

    def _on_segment(a, b, c):
        # c is collinear with a-b; is it within the bounding box?
        return (
            min(a[0], b[0]) - 1e-15 <= c[0] <= max(a[0], b[0]) + 1e-15
            and min(a[1], b[1]) - 1e-15 <= c[1] <= max(a[1], b[1]) + 1e-15
        )

    d1 = _orient(p3, p4, p1)
    d2 = _orient(p3, p4, p2)
    d3 = _orient(p1, p2, p3)
    d4 = _orient(p1, p2, p4)
    if d1 != d2 and d3 != d4:
        return True
    if d1 == 0 and _on_segment(p3, p4, p1):
        return True
    if d2 == 0 and _on_segment(p3, p4, p2):
        return True
    if d3 == 0 and _on_segment(p1, p2, p3):
        return True
    if d4 == 0 and _on_segment(p1, p2, p4):
        return True
    return False


def _ring_self_intersects(ring: list[list[float]]) -> bool:
    """Any two non-adjacent edges crossing (adjacent edges share a vertex)."""
    n = len(ring)  # closed ring: first == last
    edges = [(ring[i], ring[i + 1]) for i in range(n - 1)]
    m = len(edges)
    for i in range(m):
        # Adjacent edges (i, i+1) share vertex ring[i+1]; also first/last.
        for j in range(i + 2, m):
            if i == 0 and j == m - 1:
                continue  # first and last edges share ring[0]
            if _segments_intersect(*edges[i], *edges[j]):
                return True
    return False


def _ring_closed(ring: list[list[float]]) -> bool:
    first, last = ring[0], ring[-1]
    return first[0] == last[0] and first[1] == last[1]


def _validate_ring(ring: object, res: GeometryResult, label: str) -> bool:
    if not isinstance(ring, list) or not ring:
        _error(res, label, "Ring must be a non-empty array of [lon, lat] positions.")
        return False
    if not all(
        isinstance(p, (list, tuple))
        and len(p) == 2
        and isinstance(p[0], (int, float))
        and isinstance(p[1], (int, float))
        for p in ring
    ):
        _error(res, label, "Every position must be a [lon, lat] pair of numbers.")
        return False
    if len(ring) > MAX_POINTS_PER_RING:
        _error(
            res,
            label,
            f"Ring has more than {MAX_POINTS_PER_RING} points — rejected as unbounded input.",
        )
        return False
    for i, p in enumerate(ring):
        lon, lat = float(p[0]), float(p[1])
        if not (math.isfinite(lon) and math.isfinite(lat)):
            _error(res, label, f"Position {i} has non-finite coordinates.")
            return False
        if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
            _error(res, label, f"Position {i} is outside lon/lat ranges (lon ±180, lat ±90).")
            return False
    if len(ring) < 4:
        _error(res, label, "A linear ring needs at least 4 positions (closed triangle minimum).")
        return False
    if not _ring_closed(ring):
        _error(res, label, "Ring is not closed (first and last positions must match).")
        return False
    if _ring_self_intersects(ring):
        _error(res, label, "Ring is self-intersecting — reject or fix the boundary before import.")
        return False
    return True


def _polygon_area_m2(rings: list[list[list[float]]]) -> float:
    """Outer ring minus holes, per polygon."""
    if not rings:
        return 0.0
    area = _ring_area_signed_m2(rings[0])
    for hole in rings[1:]:
        area -= _ring_area_signed_m2(hole)
    return area


def _bbox_of(rings: list[list[list[float]]]) -> list[float]:
    points = [p for ring in rings for p in ring]
    return [
        min(p[0] for p in points),
        min(p[1] for p in points),
        max(p[0] for p in points),
        max(p[1] for p in points),
    ]


def _centroid_of(rings: list[list[list[float]]]) -> list[float]:
    # Closed rings repeat their first point at the end — drop it so the
    # vertex average is the true ring centroid.
    points = [p for ring in rings for p in ring[:-1]]
    return [
        sum(p[0] for p in points) / len(points),
        sum(p[1] for p in points) / len(points),
    ]


def _ring_centroid(ring: list[list[float]]) -> list[float]:
    return _centroid_of([ring])


def _proper_crossing(p1, p2, p3, p4) -> bool:
    """Strict segment crossing: interiors intersect at a single point.
    Touching (collinear overlap or shared endpoints) is NOT a crossing — two
    adjacent fields sharing an edge touch but share no area."""

    def _orient(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(v) < 1e-15:
            return 0
        return 1 if v > 0 else -1

    d1 = _orient(p3, p4, p1)
    d2 = _orient(p3, p4, p2)
    d3 = _orient(p1, p2, p3)
    d4 = _orient(p1, p2, p4)
    # Strictly opposite sides on BOTH tests — any zero means an endpoint
    # or edge merely touches, which is not shared area.
    return d1 * d2 < 0 and d3 * d4 < 0


def _rings_area_conflict(ring_a: list[list[float]], ring_b: list[list[float]]) -> bool:
    """True when two validated rings share actual area (not just boundary).

    Used where overlapping rings would distort arithmetic — holes inside a
    polygon and MultiPolygon parts — so it is deliberately stricter than
    field-vs-field overlap detection.
    """
    if _point_in_ring(_ring_centroid(ring_a), ring_b):
        return True
    if _point_in_ring(_ring_centroid(ring_b), ring_a):
        return True
    for p in ring_a:
        if _point_in_ring(p, ring_b):
            return True
    for p in ring_b:
        if _point_in_ring(p, ring_a):
            return True
    # Segment-interior sample points: collinear-overlap configurations
    # (offset rectangles sharing an edge direction) have no strictly-inside
    # vertex, but the shared area is real (review-02 case 1).
    for p in _ring_edge_midpoints(ring_a):
        if _point_in_ring(p, ring_b):
            return True
    for p in _ring_edge_midpoints(ring_b):
        if _point_in_ring(p, ring_a):
            return True
    edges_b = [(ring_b[i], ring_b[i + 1]) for i in range(len(ring_b) - 1)]
    for i in range(len(ring_a) - 1):
        for eb in edges_b:
            if _proper_crossing(ring_a[i], ring_a[i + 1], *eb):
                return True
    return False


def validate_geometry(geometry: object, crs: str | None = None) -> GeometryResult:
    """Validate a GeoJSON Polygon/MultiPolygon and derive area/bbox/centroid."""
    res = GeometryResult(valid=False)
    crs_norm = (crs or DEFAULT_CRS).strip().upper()
    if crs_norm not in SUPPORTED_CRS:
        _error(
            res,
            "crs",
            f"Unsupported CRS '{crs}': provide WGS84 lon/lat (EPSG:4326 / CRS84).",
        )
        return res
    if not isinstance(geometry, dict) or "type" not in geometry:
        _error(res, "geometry", "Geometry must be a GeoJSON object with a type.")
        return res
    gtype = geometry.get("type")
    if gtype not in ("Polygon", "MultiPolygon"):
        _error(res, "geometry.type", "Only Polygon and MultiPolygon geometries are supported.")
        return res

    polygons: list[list[list[list[float]]]] = []
    if gtype == "Polygon":
        polygons.append(geometry.get("coordinates"))
    else:
        coords = geometry.get("coordinates")
        if not isinstance(coords, list) or not coords:
            _error(res, "geometry.coordinates", "MultiPolygon needs a non-empty list of polygons.")
            return res
        if len(coords) > MAX_POLYGONS_PER_FEATURE:
            _error(res, "geometry.coordinates", "MultiPolygon exceeds the demo limit of 64 parts.")
            return res
        polygons.extend(coords)

    total_area = 0.0
    all_rings: list[list[list[float]]] = []
    for pi, rings in enumerate(polygons):
        label = "geometry.coordinates" if gtype == "Polygon" else f"geometry.coordinates[{pi}]"
        if not isinstance(rings, list) or not rings:
            _error(res, label, "Polygon needs at least an outer ring.")
            return res
        for ri, ring in enumerate(rings):
            ring_label = f"{label}[{ri}]" if ri else label
            if not _validate_ring(ring, res, ring_label):
                return res
        # Holes must lie inside their exterior ring and not overlap each
        # other — an outside or overlapping hole would silently distort the
        # subtracted area (review-01 Task 2). The centroid alone is not
        # enough: a hole whose centroid is inside but whose boundary pokes
        # outside is equally invalid (review-02 case 2) — every hole vertex
        # and edge midpoint must be inside or on the exterior.
        exterior = rings[0]
        for hi, hole in enumerate(rings[1:]):
            hole_label = f"{label}[{hi + 1}]"
            for p in list(hole) + _ring_edge_midpoints(hole):
                if _ring_strictly_outside(p, exterior):
                    _error(res, hole_label, "Hole is not inside its exterior ring.")
                    return res
            for hj in range(hi):
                other_hole = rings[1 + hj]
                if _rings_area_conflict(hole, other_hole):
                    _error(
                        res,
                        hole_label,
                        "Hole overlaps another hole in the same polygon.",
                    )
                    return res
        ring_area = _polygon_area_m2(rings)
        if ring_area <= 0.0:
            _error(res, label, "Polygon has zero or negative area.")
            return res
        total_area += ring_area
        all_rings.extend(rings)

    # MultiPolygon parts must not overlap — overlapping parts would inflate
    # the computed acreage by counting the shared area twice.
    if gtype == "MultiPolygon" and len(polygons) > 1:
        for i in range(len(polygons)):
            for j in range(i + 1, len(polygons)):
                if _rings_area_conflict(polygons[i][0], polygons[j][0]):
                    _error(
                        res,
                        f"geometry.coordinates[{j}]",
                        "MultiPolygon parts overlap — overlapping boundaries would "
                        "double-count the shared acreage.",
                    )
                    return res

    # Reasonable extent guard, applied to the whole geometry.
    bbox = _bbox_of(all_rings)
    if (bbox[2] - bbox[0]) > MAX_BBOX_SPAN_DEG or (bbox[3] - bbox[1]) > MAX_BBOX_SPAN_DEG:
        _error(
            res,
            "geometry",
            f"Boundary spans more than {MAX_BBOX_SPAN_DEG} degrees — not a field; "
            "check the coordinates and CRS.",
        )
        return res

    computed_ac = round(total_area / _SQ_METERS_PER_ACRE, 2)
    if computed_ac < MIN_COMPUTED_AREA_AC:
        # Positive area that rounds to zero at persistence precision:
        # a structured refusal, never a stored zero or an exception
        # (review-02 case 4).
        _error(
            res,
            "geometry",
            f"Boundary area is smaller than the persistence precision of "
            f"{MIN_COMPUTED_AREA_AC} ac ({computed_ac} ac) — supply a materially "
            "larger boundary, or record the field without geometry.",
        )
        return res
    res.valid = True
    res.geometry = {
        "type": gtype,
        "coordinates": polygons if gtype == "MultiPolygon" else polygons[0],
    }
    res.computed_area_ac = computed_ac
    res.bbox = bbox
    res.centroid = _centroid_of(all_rings)
    return res


def compare_area(
    declared_ac: float, computed_ac: float, tolerance_pct: float = DEFAULT_AREA_TOLERANCE_PCT
) -> dict:
    """Declared vs computed acreage: both values retained, warning above tolerance.

    Total function (pre-merge maintenance): a non-positive declared OR
    computed value — impossible through the API since the 0.01 ac minimum,
    but possible in legacy rows — is reported as REVIEW_REQUIRED (invalid
    or unusable acreage) instead of raising, so no legacy zero-area record
    can turn a field read into an unhandled exception.
    """
    if declared_ac <= 0 or computed_ac <= 0:
        return {
            "declared_area_ac": round(declared_ac, 2),
            "computed_area_ac": round(computed_ac, 2),
            "difference_ac": round(computed_ac - declared_ac, 2),
            "difference_pct": 100.0 if declared_ac > 0 else None,
            "tolerance_pct": tolerance_pct,
            "status": "REVIEW_REQUIRED",
        }
    diff = computed_ac - declared_ac
    pct = abs(diff) / declared_ac * 100.0
    return {
        "declared_area_ac": round(declared_ac, 2),
        "computed_area_ac": round(computed_ac, 2),
        "difference_ac": round(diff, 2),
        "difference_pct": round(pct, 2),
        "tolerance_pct": tolerance_pct,
        "status": "WITHIN_TOLERANCE" if pct <= tolerance_pct else "REVIEW_REQUIRED",
    }


def _flatten_rings(geometry: dict) -> list[list[list[float]]]:
    if geometry["type"] == "Polygon":
        return geometry["coordinates"]
    return [ring for polygon in geometry["coordinates"] for ring in polygon]


def _point_on_ring_boundary(point: list[float], ring: list[list[float]]) -> bool:
    """The point lies exactly on one of the ring's edges (collinear, within
    the edge's bounding box). Used to make containment strict: a point on
    the boundary is NOT inside, so adjacent fields sharing an edge share no
    area (review-01 Task 2)."""
    x, y = point[0], point[1]
    for i in range(len(ring) - 1):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[i + 1][0], ring[i + 1][1]
        cross = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
        if (
            abs(cross) <= 1e-14
            and min(x1, x2) - 1e-15 <= x <= max(x1, x2) + 1e-15
            and (min(y1, y2) - 1e-15 <= y <= max(y1, y2) + 1e-15)
        ):
            return True
    return False


def _point_in_ring(point: list[float], ring: list[list[float]]) -> bool:
    """Strict point-in-polygon: a point exactly on the boundary is NOT
    inside (edge cases resolved consistently, favoring 'not inside')."""
    if _point_on_ring_boundary(point, ring):
        return False
    x, y = point[0], point[1]
    inside = False
    n = len(ring)
    for i in range(n - 1):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[i + 1][0], ring[i + 1][1]
        if (y1 > y) != (y2 > y):
            xin = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xin > x:
                inside = not inside
    return inside


def _point_in_geometry(point: list[float], geometry: dict) -> bool:
    """Strictly interior point test: a point on any ring's boundary — the
    exterior OR a hole — is not inside (review-02 case 3: a polygon lying
    inside another field's hole touches that hole's boundary without
    overlapping the surrounding field's material)."""
    polygons = (
        [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    )
    for rings in polygons:
        if _point_in_ring(point, rings[0]) and not any(
            _point_in_ring(point, hole) or _point_on_ring_boundary(point, hole)
            for hole in rings[1:]
        ):
            return True
    return False


def _ring_edge_midpoints(ring: list[list[float]]) -> list[list[float]]:
    """Midpoints of a ring's edges — segment-interior sample points. These
    catch collinear-overlap configurations (review-02 case 1: horizontally
    offset rectangles sharing latitude edges) where no vertex is strictly
    inside the other polygon and edges only touch without properly
    crossing, yet the interiors genuinely share area."""
    return [
        [(ring[i][0] + ring[i + 1][0]) / 2.0, (ring[i][1] + ring[i + 1][1]) / 2.0]
        for i in range(len(ring) - 1)
    ]


def _ring_strictly_outside(point: list[float], ring: list[list[float]]) -> bool:
    """A point neither strictly inside the ring nor on its boundary."""
    return not _point_in_ring(point, ring) and not _point_on_ring_boundary(point, ring)


def _interior_probes(geometry: dict) -> list[list[float]]:
    """Candidate interior sample points for one geometry: the exterior
    ring's centroid plus the midpoints of the 'spokes' from that centroid
    toward each exterior vertex. A probe only counts when it is strictly
    interior to its OWN geometry — the plain flattened centroid of a
    polygon with holes can fall inside its own hole, and a point there
    belongs to neither the field nor its neighbour (review-02 case 3)."""
    polygons = (
        [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    )
    probes: list[list[float]] = []
    for rings in polygons:
        center = _ring_centroid(rings[0])
        probes.append(center)
        for v in rings[0][:-1]:
            probes.append([(center[0] + v[0]) / 2.0, (center[1] + v[1]) / 2.0])
    return probes


def geometries_overlap(a: dict, b: dict) -> bool:
    """True only when two validated geometries share actual AREA.

    Boundary-only contact (the classic adjacent quarter-sections sharing an
    edge) is explicitly not an overlap (review-01 Task 2): none of the
    vertices of one field falls inside the other, and shared edges touch
    without properly crossing. Proper edge crossings, any vertex or edge
    midpoint of one geometry falling inside the other, or an interior probe
    of one strictly inside the other (duplicates, containment) do indicate
    shared area. A polygon lying entirely inside another's hole overlaps
    nothing even when it fills that hole exactly (review-02 case 3).
    """
    rings_a = _flatten_rings(a)
    rings_b = _flatten_rings(b)
    # Boundary sample points (vertices, edge midpoints): a point of one
    # geometry strictly inside the other's interior is shared area.
    for p in [pt for ring in rings_a for pt in ring][:MAX_POINTS_PER_RING]:
        if _point_in_geometry(p, b):
            return True
    for p in [pt for ring in rings_b for pt in ring][:MAX_POINTS_PER_RING]:
        if _point_in_geometry(p, a):
            return True
    for ring in rings_a:
        for p in _ring_edge_midpoints(ring):
            if _point_in_geometry(p, b):
                return True
    for ring in rings_b:
        for p in _ring_edge_midpoints(ring):
            if _point_in_geometry(p, a):
                return True
    # Interior probes: must be strictly interior to their own geometry AND
    # strictly interior to the other (catches duplicates and containment).
    for p in _interior_probes(a):
        if _point_in_geometry(p, a) and _point_in_geometry(p, b):
            return True
    for p in _interior_probes(b):
        if _point_in_geometry(p, b) and _point_in_geometry(p, a):
            return True
    # Proper edge crossings only — touching edges share no area.
    edges_b = [(ring[i], ring[i + 1]) for ring in rings_b for i in range(len(ring) - 1)]
    for ring in rings_a:
        for i in range(len(ring) - 1):
            for eb in edges_b:
                if _proper_crossing(ring[i], ring[i + 1], *eb):
                    return True
    return False


def parse_geojson_features(document: object) -> tuple[list[dict], list[GeoIssue]]:
    """Extract feature geometries from a Feature or FeatureCollection.

    Returns (features, issues) where each feature dict is
    {properties, geometry}. Anything structurally wrong is reported as an
    issue instead of raising.
    """
    issues: list[GeoIssue] = []
    if isinstance(document, str):
        import json

        try:
            document = json.loads(document)
        except json.JSONDecodeError as exc:
            issues.append(GeoIssue("document", f"Invalid JSON: {exc.msg} at line {exc.lineno}."))
            return [], issues
    if not isinstance(document, dict):
        issues.append(GeoIssue("document", "GeoJSON input must be an object."))
        return [], issues
    doc_type = document.get("type")
    if doc_type == "Feature":
        candidates = [document]
    elif doc_type == "FeatureCollection":
        feats = document.get("features")
        if not isinstance(feats, list) or not feats:
            issues.append(
                GeoIssue("document.features", "FeatureCollection needs a non-empty features array.")
            )
            return [], issues
        candidates = feats
    else:
        issues.append(GeoIssue("document.type", "Expected a GeoJSON Feature or FeatureCollection."))
        return [], issues
    features: list[dict] = []
    for i, feat in enumerate(candidates):
        label = f"features[{i}]"
        if not isinstance(feat, dict) or feat.get("type") != "Feature":
            issues.append(GeoIssue(label, "Each entry must be a GeoJSON Feature."))
            continue
        geometry = feat.get("geometry")
        properties = feat.get("properties") or {}
        if not isinstance(properties, dict):
            issues.append(GeoIssue(f"{label}.properties", "Feature properties must be an object."))
            continue
        features.append({"properties": properties, "geometry": geometry})
    return features, issues
