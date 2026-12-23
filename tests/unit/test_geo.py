"""Unit tests for the pure-Python geospatial engine (P02, ENGINES §1)."""

import math

import pytest

from api.app.modules.farm.geo import (
    DEFAULT_AREA_TOLERANCE_PCT,
    MIN_COMPUTED_AREA_AC,
    MIN_DECLARED_AREA_AC,
    compare_area,
    geometries_overlap,
    parse_geojson_features,
    validate_geometry,
)


def _rect(lon0, lat0, dlon, dlat):
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [lon0, lat0],
                [lon0 + dlon, lat0],
                [lon0 + dlon, lat0 + dlat],
                [lon0, lat0 + dlat],
                [lon0, lat0],
            ]
        ],
    }


F1_GEOMETRY = _rect(-106.7, 52.0, 0.01, 0.005)  # the seeded demo field


class TestValidateGeometry:
    def test_valid_rectangle_computes_geodesic_area(self):
        res = validate_geometry(F1_GEOMETRY)
        assert res.valid, res.first_error
        # 0.01° lon × 0.005° lat at ~52°N ≈ 0.378 km² ≈ 93.5 acres.
        assert 90.0 < res.computed_area_ac < 97.0
        # Never degrees squared (0.01 × 0.005 = 5e-5):
        assert res.computed_area_ac > 1.0
        assert res.bbox == [-106.7, 52.0, -106.69, 52.005]
        assert res.centroid[0] == pytest.approx(-106.695, abs=1e-9)

    def test_area_matches_independent_planar_estimate(self):
        res = validate_geometry(F1_GEOMETRY)
        # Independent formula: equirectangular at mid-latitude.
        r = 6378137.0
        w = math.radians(0.01) * math.cos(math.radians(52.0025)) * r
        h = math.radians(0.005) * r
        expected_ac = w * h / 4046.8564224
        assert res.computed_area_ac == pytest.approx(expected_ac, rel=0.01)

    def test_unclosed_ring_rejected(self):
        g = _rect(-1.0, -1.0, 0.1, 0.1)
        g["coordinates"][0] = g["coordinates"][0][:-1]
        res = validate_geometry(g)
        assert not res.valid
        assert any("not closed" in e.message for e in res.errors)

    def test_self_intersecting_bowtie_rejected(self):
        g = {
            "type": "Polygon",
            "coordinates": [
                [[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]],
            ],
        }
        res = validate_geometry(g)
        assert not res.valid
        assert any("self-intersecting" in e.message for e in res.errors)

    def test_too_few_positions_rejected(self):
        res = validate_geometry({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [0, 0]]]})
        assert not res.valid
        assert any("at least 4" in e.message for e in res.errors)

    def test_out_of_range_coordinates_rejected(self):
        g = _rect(0, 0, 0.1, 0.1)
        g["coordinates"][0][1] = [0.05, 95.0]
        res = validate_geometry(g)
        assert not res.valid
        assert any("outside lon/lat" in e.message for e in res.errors)

    def test_non_finite_coordinates_rejected(self):
        g = _rect(0, 0, 0.1, 0.1)
        g["coordinates"][0][1] = [float("nan"), 0.05]
        res = validate_geometry(g)
        assert not res.valid
        assert any("non-finite" in e.message for e in res.errors)

    def test_unsupported_crs_rejected_before_geometry(self):
        res = validate_geometry(F1_GEOMETRY, crs="EPSG:26913")
        assert not res.valid
        assert res.errors[0].field == "crs"
        assert "26913" in res.errors[0].message

    def test_accepted_crs_spellings(self):
        for crs in (None, "EPSG:4326", "urn:ogc:def:crs:OGC:1.3:CRS84"):
            assert validate_geometry(F1_GEOMETRY, crs=crs).valid

    def test_wrong_geometry_type_rejected(self):
        res = validate_geometry({"type": "Point", "coordinates": [0, 0]})
        assert not res.valid
        assert any("Polygon" in e.message for e in res.errors)

    def test_multipolygon_with_hole_subtracts(self):
        outer = _rect(0, 0, 0.02, 0.02)
        hole = _rect(0.005, 0.005, 0.005, 0.005)
        multi = {
            "type": "MultiPolygon",
            "coordinates": [
                [
                    outer["coordinates"][0],
                    hole["coordinates"][0],
                ]
            ],
        }
        res = validate_geometry(multi)
        assert res.valid, res.first_error
        outer_only = validate_geometry(outer)
        hole_only = validate_geometry(hole)
        assert res.computed_area_ac == pytest.approx(
            outer_only.computed_area_ac - hole_only.computed_area_ac, abs=0.02
        )

    def test_two_part_multipolygon_sums(self):
        a = validate_geometry(_rect(0, 0, 0.01, 0.01))
        b = validate_geometry(_rect(2, 2, 0.01, 0.01))
        part_a = _rect(0, 0, 0.01, 0.01)["coordinates"]
        part_b = _rect(2, 2, 0.01, 0.01)["coordinates"]
        multi = validate_geometry({"type": "MultiPolygon", "coordinates": [part_a, part_b]})
        assert multi.valid
        assert multi.computed_area_ac == pytest.approx(
            a.computed_area_ac + b.computed_area_ac, abs=0.01
        )

    def test_overlapping_multipolygon_parts_rejected(self):
        """Review-01 Task 2: overlapping parts would inflate the acreage by
        counting the shared area twice."""
        overlap_a = _rect(0, 0, 0.02, 0.02)["coordinates"]
        overlap_b = _rect(0.01, 0.01, 0.02, 0.02)["coordinates"]
        res = validate_geometry({"type": "MultiPolygon", "coordinates": [overlap_a, overlap_b]})
        assert not res.valid
        assert "double-count" in res.first_error

    def test_adjacent_multipolygon_parts_sharing_edge_accepted(self):
        touching_b = _rect(0.01, 0, 0.01, 0.01)["coordinates"]  # shares x=0.01 edge
        part_a = _rect(0, 0, 0.01, 0.01)["coordinates"]
        res = validate_geometry({"type": "MultiPolygon", "coordinates": [part_a, touching_b]})
        assert res.valid, res.first_error

    def test_hole_outside_exterior_rejected(self):
        """Review-01 Task 2: a hole must lie inside its exterior ring."""
        outer = _rect(0, 0, 0.02, 0.02)
        stray_hole = _rect(0.1, 0.1, 0.005, 0.005)  # completely outside
        outer_ring = outer["coordinates"][0]
        stray_ring = stray_hole["coordinates"][0]
        res = validate_geometry({"type": "Polygon", "coordinates": [outer_ring, stray_ring]})
        assert not res.valid
        assert "not inside" in res.first_error

    def test_overlapping_holes_rejected(self):
        """Two holes sharing area would double-subtract and distort acreage."""
        outer = _rect(0, 0, 0.02, 0.02)
        hole_a = _rect(0.002, 0.002, 0.008, 0.008)
        hole_b = _rect(0.006, 0.006, 0.008, 0.008)  # overlaps hole_a
        res = validate_geometry(
            {
                "type": "Polygon",
                "coordinates": [
                    outer["coordinates"][0],
                    hole_a["coordinates"][0],
                    hole_b["coordinates"][0],
                ],
            }
        )
        assert not res.valid
        assert "overlaps another hole" in res.first_error

    def test_unreasonable_extent_rejected(self):
        """A boundary spanning continents is not a field (extent guard)."""
        res = validate_geometry(_rect(0, 0, 40.0, 20.0))
        assert not res.valid
        assert "spans more than" in res.first_error

    def test_degenerate_collinear_ring_rejected_structurally(self):
        """Zero-area garbage yields a structured error, never a crash."""
        res = validate_geometry(
            {
                "type": "Polygon",
                "coordinates": [[[0, 0], [1, 0], [2, 0], [0, 0]]],
            }
        )
        assert not res.valid  # collinear ring → zero area
        assert res.first_error  # structured message, no exception

    def test_saskatchewan_scale_fixture_area(self):
        """Realistic Prairie quarter-section scale: ~1.6 km² ≈ 400 ac."""
        res = validate_geometry(_rect(-106.7, 51.9, 0.0155, 0.0145))
        assert res.valid
        # 0.0155° lon ≈ 1059 m; 0.0145° lat ≈ 1603 m → ~403 ac
        assert 380.0 < res.computed_area_ac < 425.0


class TestReview02GeospatialGaps:
    """Review-02 Task 1: the four correctness gaps, as specified."""

    def test_horizontally_offset_rectangles_overlap(self):
        """Case 1: identical latitude ranges, overlapping longitude ranges,
        neither centroid inside the other — genuine positive-area
        intersection that vertex/centroid/proper-crossing tests alone miss."""
        a = validate_geometry(_rect(-106.700, 52.000, 0.020, 0.010))
        b = validate_geometry(_rect(-106.685, 52.000, 0.020, 0.010))
        assert a.valid and b.valid
        assert geometries_overlap(a.geometry, b.geometry)

    def test_offset_rectangles_as_multipolygon_parts_rejected(self):
        """Case 1 equivalence: the same offset pair as MultiPolygon parts
        would double-count the shared acreage — rejected."""
        part_a = _rect(-106.700, 52.000, 0.020, 0.010)["coordinates"]
        part_b = _rect(-106.685, 52.000, 0.020, 0.010)["coordinates"]
        res = validate_geometry({"type": "MultiPolygon", "coordinates": [part_a, part_b]})
        assert not res.valid
        assert "double-count" in res.first_error

    def test_offset_rectangles_as_overlapping_holes_rejected(self):
        """Case 1 equivalence: the same offset pair as two holes would
        double-subtract — rejected."""
        exterior = _rect(0, 0, 0.04, 0.02)["coordinates"][0]
        hole_a = _rect(0.005, 0.005, 0.015, 0.01)["coordinates"][0]
        hole_b = _rect(0.015, 0.005, 0.015, 0.01)["coordinates"][0]
        res = validate_geometry({"type": "Polygon", "coordinates": [exterior, hole_a, hole_b]})
        assert not res.valid
        assert "overlaps another hole" in res.first_error

    def test_hole_extending_outside_exterior_rejected(self):
        """Case 2: hole centroid inside the exterior, boundary outside."""
        exterior = _rect(0, 0, 0.02, 0.02)["coordinates"][0]
        poking_hole = [
            [0.005, 0.010],
            [0.030, 0.010],  # pokes outside the 0.02 exterior
            [0.030, 0.015],
            [0.005, 0.015],
            [0.005, 0.010],
        ]
        res = validate_geometry({"type": "Polygon", "coordinates": [exterior, poking_hole]})
        assert not res.valid
        assert "not inside" in res.first_error

    def test_polygon_inside_hole_is_not_an_overlap(self):
        """Case 3: a polygon entirely inside another field's hole does not
        overlap the surrounding field, even in boundary contact."""
        big = _rect(0, 0, 0.02, 0.02)
        hole = _rect(0.005, 0.005, 0.01, 0.01)
        surrounding = validate_geometry(
            {
                "type": "Polygon",
                "coordinates": [big["coordinates"][0], hole["coordinates"][0]],
            }
        )
        assert surrounding.valid

        # Filling the hole exactly (full boundary contact):
        filling = validate_geometry(hole)
        assert not geometries_overlap(filling.geometry, surrounding.geometry)

        # Strictly inside the hole:
        inner = validate_geometry(_rect(0.006, 0.006, 0.008, 0.008))
        assert not geometries_overlap(inner.geometry, surrounding.geometry)

        # Crossing the hole boundary into the surrounding material IS an
        # overlap (still detected):
        crossing = validate_geometry(_rect(0.005, 0.005, 0.012, 0.012))
        assert geometries_overlap(crossing.geometry, surrounding.geometry)

    def test_tiny_positive_geometry_rejected_structurally(self):
        """Case 4: positive area below persistence precision (0.01 ac)
        yields a structured validation error — never a stored zero or an
        unhandled exception downstream."""
        res = validate_geometry(_rect(0, 0, 0.00001, 0.00001))  # ~1.2 m²
        assert not res.valid
        assert "persistence precision" in res.first_error

    def test_compare_area_nonpositive_computed_is_structural(self):
        """Case 4 defense: a non-positive computed value compares as
        REVIEW_REQUIRED instead of raising."""
        out = compare_area(declared_ac=100.0, computed_ac=0.0)
        assert out["status"] == "REVIEW_REQUIRED"


class TestAreaComparison:
    def test_within_tolerance(self):
        out = compare_area(declared_ac=100.0, computed_ac=102.0)
        assert out["status"] == "WITHIN_TOLERANCE"
        assert out["difference_pct"] == 2.0

    def test_review_required_above_default_5pct(self):
        out = compare_area(declared_ac=100.0, computed_ac=106.0)
        assert out["status"] == "REVIEW_REQUIRED"
        assert out["tolerance_pct"] == DEFAULT_AREA_TOLERANCE_PCT
        # Both values retained, difference explicit:
        assert out["declared_area_ac"] == 100.0
        assert out["computed_area_ac"] == 106.0
        assert out["difference_ac"] == 6.0

    def test_custom_tolerance(self):
        assert compare_area(100.0, 103.0, tolerance_pct=2.0)["status"] == "REVIEW_REQUIRED"

    def test_nonpositive_declared_is_structural(self):
        """Pre-merge maintenance: legacy zero/negative declared acreage must
        compare structurally (REVIEW_REQUIRED), never raise — no legacy
        record can break a field read."""
        out = compare_area(declared_ac=0.0, computed_ac=10.0)
        assert out["status"] == "REVIEW_REQUIRED"
        assert out["difference_pct"] is None
        out_neg = compare_area(declared_ac=-1.0, computed_ac=10.0)
        assert out_neg["status"] == "REVIEW_REQUIRED"

    def test_declared_minimum_constant(self):
        """The declared and computed minimums share the persistence
        precision of the acreage columns (Numeric(10, 2))."""
        assert MIN_DECLARED_AREA_AC == MIN_COMPUTED_AREA_AC == 0.01


class TestOverlap:
    def test_identical_geometry_overlaps(self):
        a = validate_geometry(F1_GEOMETRY)
        assert geometries_overlap(a.geometry, a.geometry)

    def test_partial_overlap(self):
        a = validate_geometry(_rect(0, 0, 0.02, 0.02))
        b = validate_geometry(_rect(0.01, 0.01, 0.02, 0.02))
        assert geometries_overlap(a.geometry, b.geometry)

    def test_disjoint_do_not_overlap(self):
        a = validate_geometry(_rect(0, 0, 0.01, 0.01))
        b = validate_geometry(_rect(1.0, 1.0, 0.01, 0.01))
        assert not geometries_overlap(a.geometry, b.geometry)

    def test_touching_edges_are_not_area_overlap(self):
        """Review-01 Task 2: adjacent fields sharing only a boundary edge do
        NOT overlap — boundary contact is distinguished from shared area.
        (Expectation changed from the original review: previously any edge
        contact counted as overlap.)"""
        a = validate_geometry(_rect(0, 0, 0.01, 0.01))
        b = validate_geometry(_rect(0.01, 0, 0.01, 0.01))  # shares the x=0.01 edge
        assert not geometries_overlap(a.geometry, b.geometry)
        # …while genuinely crossing into the neighbour is still an overlap:
        c = validate_geometry(_rect(0.005, 0.005, 0.01, 0.01))
        assert geometries_overlap(a.geometry, c.geometry)


class TestParseGeoJson:
    def test_feature_collection(self):
        doc = {
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {"ref": "F9"}, "geometry": F1_GEOMETRY}],
        }
        feats, issues = parse_geojson_features(doc)
        assert not issues
        assert len(feats) == 1 and feats[0]["properties"]["ref"] == "F9"

    def test_single_feature(self):
        feats, issues = parse_geojson_features(
            {"type": "Feature", "properties": {}, "geometry": F1_GEOMETRY}
        )
        assert not issues and len(feats) == 1

    def test_invalid_json_string(self):
        feats, issues = parse_geojson_features("{not json")
        assert feats == [] and "Invalid JSON" in issues[0].message

    def test_bare_geometry_rejected(self):
        feats, issues = parse_geojson_features(F1_GEOMETRY)
        assert feats == []
        assert any("Feature" in i.message for i in issues)

    def test_empty_collection_rejected(self):
        feats, issues = parse_geojson_features({"type": "FeatureCollection", "features": []})
        assert feats == []
        assert any("non-empty" in i.message for i in issues)
