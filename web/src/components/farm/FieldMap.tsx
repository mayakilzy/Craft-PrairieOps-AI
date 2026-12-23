import { useMemo } from "react";
import type { FieldItem, GeoJSONGeometry } from "../../api/types";

/**
 * Local vector field map (P02, ENGINES §1 / UX §2): renders the active
 * organization's field boundaries as inline SVG with a text alternative —
 * no external basemap dependency, so the twin stays fully usable offline.
 * Selection highlights a field; same-season overlaps render with an amber
 * outline. The map is decorative-plus-navigational: the fields table below
 * remains the accessible source of the same data.
 */

type Ring = [number, number][];

function ringsOf(geometry: GeoJSONGeometry): Ring[] {
  if (geometry.type === "Polygon") return geometry.coordinates as Ring[];
  if (geometry.type === "MultiPolygon")
    return (geometry.coordinates as Ring[][]).flat();
  return [];
}

export function FieldMap({
  fields,
  selectedRef,
  onSelect,
}: {
  fields: FieldItem[];
  selectedRef: string | null;
  onSelect: (ref: string) => void;
}) {
  const view = useMemo(() => {
    const rings = fields.flatMap((f) => ringsOf(f.geometry));
    const points = rings.flat();
    if (points.length === 0) return null;
    const lons = points.map((p) => p[0]);
    const lats = points.map((p) => p[1]);
    const pad = 0.002; // breathing room around the bbox
    return {
      minLon: Math.min(...lons) - pad,
      maxLon: Math.max(...lons) + pad,
      minLat: Math.min(...lats) - pad,
      maxLat: Math.max(...lats) + pad,
    };
  }, [fields]);

  if (!view) {
    return (
      <p className="muted" role="note">
        No field boundaries to draw yet — import a GeoJSON file or add a
        field with geometry.
      </p>
    );
  }

  const width = 640;
  const height = 400;
  const x = (lon: number) =>
    ((lon - view.minLon) / (view.maxLon - view.minLon)) * width;
  const y = (lat: number) =>
    height - ((lat - view.minLat) / (view.maxLat - view.minLat)) * height;

  return (
    <figure className="map-figure" role="img" aria-label="Field boundary map">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="field-map"
        data-testid="field-map"
      >
        <rect x={0} y={0} width={width} height={height} className="map-bg" />
        {fields.map((field) =>
          ringsOf(field.geometry).map((ring, i) => {
            const closed = ring.length > 1 ? ring : [];
            const d =
              closed.length > 0
                ? `M ${closed
                    .map((p) => `${x(p[0]).toFixed(1)} ${y(p[1]).toFixed(1)}`)
                    .join(" L ")} Z`
                : "";
            const selected = field.ref === selectedRef;
            const overlapping = field.overlap_with.length > 0;
            return (
              <path
                key={`${field.ref}-${i}`}
                d={d}
                className={[
                  "field-polygon",
                  selected ? "selected" : "",
                  overlapping ? "overlapping" : "",
                ].join(" ")}
                onClick={() => onSelect(field.ref)}
                role="button"
                aria-label={`Field ${field.ref} (${field.name})`}
              />
            );
          }),
        )}
        {fields.map((field) => {
          const rings = ringsOf(field.geometry);
          if (rings.length === 0) return null;
          const pts = rings.flat();
          const cx = pts.reduce((s, p) => s + p[0], 0) / pts.length;
          const cy = pts.reduce((s, p) => s + p[1], 0) / pts.length;
          return (
            <text
              key={`label-${field.ref}`}
              x={x(cx)}
              y={y(cy)}
              className="field-label"
              textAnchor="middle"
              onClick={() => onSelect(field.ref)}
            >
              {field.ref}
            </text>
          );
        })}
      </svg>
      <figcaption className="muted">
        Local vector map (EPSG:4326 boundaries, drawn to scale) — no external
        basemap required, so the twin works offline. Amber outlines mark
        same-season overlaps. Attribution: AgentCraft synthetic demo
        geometries, not actual parcel boundaries.
      </figcaption>
    </figure>
  );
}
