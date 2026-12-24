import { useCallback, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { useApi } from "../hooks/useApi";
import { ApiError, apiSend } from "../api/client";
import type {
  AvailabilityItem,
  FarmSummary,
  FieldItem,
  FieldsResponse,
  MachineItem,
  OperatorItem,
  SeasonItem,
  StorageItem,
  TaskItem,
} from "../api/types";
import { ErrorState } from "../components/ErrorState";
import { LoadingState } from "../components/LoadingState";
import { ProvenanceBadge } from "../components/ProvenanceBadge";
import { FieldMap } from "../components/farm/FieldMap";
import { ImportWizard } from "../components/farm/ImportWizard";
import { EconomicsPanel } from "../components/farm/EconomicsPanel";
import { PlannerPanel } from "../components/farm/PlannerPanel";
import { SignalsPanel } from "../components/farm/SignalsPanel";
import { ResourceCenter } from "../components/farm/ResourceTables";

type Tab = "twin" | "resources" | "signals" | "planner" | "economics" | "import";

/** Farm digital twin portal (P02): map, fields with validated geometry,
 * acreage/asset summary, resource center, work tasks and CSV/GeoJSON import.
 * All data is org-scoped server-side; this page only renders what the API
 * already authorized. */
export function FarmPortal() {
  const { me } = useAuth();
  const [tab, setTab] = useState<Tab>("twin");
  const [selectedRef, setSelectedRef] = useState<string | null>(null);
  const isFarmOrg = me?.org.type === "FARM";
  const canManage = me?.permissions.includes("farm.manage") ?? false;
  const canExport = me?.permissions.includes("farm.export") ?? false;

  const fields = useApi<FieldsResponse>("/api/v1/farm/fields");
  const summary = useApi<FarmSummary>("/api/v1/farm/summary");
  const seasons = useApi<{ items: SeasonItem[] }>("/api/v1/farm/seasons");
  const machines = useApi<{ items: MachineItem[] }>("/api/v1/farm/machines");
  const operators = useApi<{ items: OperatorItem[] }>("/api/v1/farm/operators");
  const availability = useApi<{ items: AvailabilityItem[] }>(
    "/api/v1/farm/availability",
  );
  const storage = useApi<{ items: StorageItem[] }>("/api/v1/farm/storage");
  const tasks = useApi<{ items: TaskItem[] }>("/api/v1/farm/tasks");

  const reloadAll = useCallback(() => {
    void fields.reload();
    void summary.reload();
    void seasons.reload();
    void machines.reload();
    void operators.reload();
    void availability.reload();
    void storage.reload();
    void tasks.reload();
  }, [fields, summary, seasons, machines, operators, availability, storage, tasks]);

  if (!isFarmOrg) {
    return (
      <div className="portal">
        <header className="portal-head">
          <h1>Farm portal</h1>
        </header>
        <p className="form-error" role="alert">
          Farm data requires a farm organization membership — you are signed
          in to a {me?.org.type.toLowerCase()} organization, so no farm
          records are shown.
        </p>
      </div>
    );
  }

  const activeFields = (fields.data?.items ?? []).filter(
    (f) => f.state === "ACTIVE",
  );

  return (
    <div className="portal">
      <header className="portal-head">
        <h1>Farm portal — digital twin</h1>
        <p>
          Fields with validated boundaries, acreage review, resources and work
          for <strong>{me?.org.name}</strong> — scoped to your organization.
          All records are SYNTHETIC demo data.
        </p>
      </header>

      <nav className="tab-nav" aria-label="Farm portal sections">
          {(
            [
              ["twin", "Digital twin"],
              ["resources", "Resources & work"],
              ["signals", "Weather / crop"],
              ["planner", "Harvest plan"],
              ["economics", "Economics & decisions"],
              ["import", "Import / export"],
            ] as [Tab, string][]
          ).map(([id, label]) => (
          <button
            key={id}
            className={tab === id ? "active" : ""}
            onClick={() => setTab(id)}
            aria-current={tab === id ? "page" : undefined}
          >
            {label}
          </button>
        ))}
      </nav>

      {tab === "twin" && (
        <TwinTab
          summaryData={summary.data}
          summaryLoading={summary.loading}
          summaryError={summary.error}
          summaryReload={summary.reload}
          fields={fields}
          activeFields={activeFields}
          seasons={seasons.data?.items ?? []}
          selectedRef={selectedRef}
          onSelect={setSelectedRef}
          canManage={canManage}
          canExport={canExport}
          onChanged={reloadAll}
        />
      )}

      {tab === "resources" && (
        <ResourceCenter
          fields={(fields.data?.items ?? []).map((f) => ({
            ref: f.ref,
            name: f.name,
            state: f.state,
          }))}
          machines={machines.data?.items ?? []}
          operators={operators.data?.items ?? []}
          availability={availability.data?.items ?? []}
          storage={storage.data?.items ?? []}
          tasks={tasks.data?.items ?? []}
          timezone={summary.data?.display_timezone ?? "UTC"}
          canManage={canManage}
          onChanged={reloadAll}
        />
      )}

      {tab === "signals" && (
        <SignalsPanel
          fields={(fields.data?.items ?? [])
            .filter((f) => f.state === "ACTIVE")
            .map((f) => ({ ref: f.ref, name: f.name }))}
          canManage={canManage}
          onChanged={reloadAll}
        />
      )}

      {tab === "planner" && <PlannerPanel canManage={canManage} />}
      {tab === "economics" && <EconomicsPanel canManage={canManage} />}

      {tab === "import" && (
        <>
          <ImportWizard onCommitted={reloadAll} />
          {canExport && (
            <section className="card" aria-labelledby="export-heading">
              <h2 id="export-heading">Exports (your organization only)</h2>
              <p className="muted">
                Every export is audited and carries its source and units in
                the header/properties.
              </p>
              <p className="button-row">
                <a className="button small" href="/api/v1/farm/export.csv">
                  Fields (CSV)
                </a>{" "}
                <a className="button small" href="/api/v1/farm/export.geojson">
                  Fields (GeoJSON)
                </a>{" "}
                <a
                  className="button small"
                  href="/api/v1/farm/resources/export.csv?record_type=machines"
                >
                  Machines (CSV)
                </a>{" "}
                <a
                  className="button small"
                  href="/api/v1/farm/resources/export.csv?record_type=operators"
                >
                  Operators (CSV)
                </a>{" "}
                <a
                  className="button small"
                  href="/api/v1/farm/resources/export.csv?record_type=tasks"
                >
                  Tasks (CSV)
                </a>
              </p>
            </section>
          )}
        </>
      )}
    </div>
  );
}

function TwinTab({
  summaryData,
  summaryLoading,
  summaryError,
  summaryReload,
  fields,
  activeFields,
  seasons,
  selectedRef,
  onSelect,
  canManage,
  canExport,
  onChanged,
}: {
  summaryData: FarmSummary | null;
  summaryLoading: boolean;
  summaryError: string | null;
  summaryReload: () => void;
  fields: { data: FieldsResponse | null; loading: boolean; error: string | null; reload: () => void };
  activeFields: FieldItem[];
  seasons: SeasonItem[];
  selectedRef: string | null;
  onSelect: (ref: string) => void;
  canManage: boolean;
  canExport: boolean;
  onChanged: () => void;
}) {
  const [readinessField, setReadinessField] = useState<string>("");
  const [readinessStatus, setReadinessStatus] = useState("READY");
  const [readinessMoisture, setReadinessMoisture] = useState("");
  const [readinessError, setReadinessError] = useState<string | null>(null);

  async function submitReadiness(): Promise<void> {
    setReadinessError(null);
    try {
      const payload: Record<string, unknown> = { status: readinessStatus };
      if (readinessMoisture) payload.moisture_pct = Number(readinessMoisture);
      await apiSend(
        `/api/v1/farm/fields/${readinessField || activeFields[0]?.ref}/readiness`,
        "POST",
        payload,
      );
      setReadinessMoisture("");
      onChanged();
    } catch (e) {
      setReadinessError(
        e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed.",
      );
    }
  }

  const overlapPairs = summaryData?.fields.overlap_pairs ?? [];

  return (
    <>
      <section className="card summary-grid" aria-labelledby="summary-heading">
        <h2 id="summary-heading" className="sr-only">
          Farm summary
        </h2>
        {summaryLoading ? (
          <LoadingState label="Loading summary…" />
        ) : summaryError ? (
          <ErrorState message={summaryError} onRetry={summaryReload} />
        ) : summaryData ? (
          <>
            <div className="summary-card" data-testid="summary-acreage">
              <h3>Acreage ({summaryData.acreage.area_unit})</h3>
              <p className="summary-num">{summaryData.acreage.declared_total_ac}</p>
              <p className="muted">
                declared · {summaryData.acreage.computed_total_ac} computed
                (geometry) · {summaryData.acreage.review_count} flagged for
                review
              </p>
              <p className="muted">
                Per season:{" "}
                {summaryData.acreage.by_season
                  .map((s) => `${s.season_ref} ${s.declared_total_ac} ac`)
                  .join(" · ")}
                {summaryData.acreage.overlap_unresolved && (
                  <span className="badge warn">
                    {" "}
                    overlaps unresolved — totals are not unique physical
                    acreage
                  </span>
                )}
              </p>
            </div>
            <div className="summary-card">
              <h3>Fields</h3>
              <p className="summary-num">{summaryData.fields.active}</p>
              <p className="muted">active · {summaryData.fields.archived} archived</p>
            </div>
            <div className="summary-card">
              <h3>Assets</h3>
              <p className="summary-num">
                {summaryData.assets.machines_active}/{summaryData.assets.machines}
              </p>
              <p className="muted">
                machines active · {summaryData.assets.operators} operators ·{" "}
                {summaryData.assets.storage} storage (
                {summaryData.assets.storage_capacity_tonnes} t)
              </p>
            </div>
            <div className="summary-card">
              <h3>Open work</h3>
              <p className="summary-num">{summaryData.tasks.remaining_area_ac}</p>
              <p className="muted">
                acres remaining · {summaryData.tasks.pending} pending ·{" "}
                {summaryData.tasks.in_progress} in progress
              </p>
            </div>
            <div className="summary-card">
              <h3>Freshness</h3>
              <p className="muted">
                Latest ingest{" "}
                {summaryData.freshness.latest_ingested_at
                  ? new Date(summaryData.freshness.latest_ingested_at).toLocaleString()
                  : "—"}{" "}
                · source {summaryData.freshness.source} · displayed in{" "}
                {summaryData.display_timezone}
              </p>
            </div>
          </>
        ) : null}
      </section>

      {overlapPairs.length > 0 && (
        <p className="notice" role="alert">
          {overlapPairs.map((p, i) => (
            <span key={i}>
              Same-season overlap between <strong>{p.fields.join(" and ")}</strong>:{" "}
              {p.message}{" "}
            </span>
          ))}
        </p>
      )}

      <section className="card" aria-labelledby="map-heading">
        <h2 id="map-heading">Field map</h2>
        {fields.loading ? (
          <LoadingState label="Loading fields…" />
        ) : fields.error ? (
          <ErrorState message={fields.error} onRetry={fields.reload} />
        ) : (
          <FieldMap
            fields={activeFields}
            selectedRef={selectedRef}
            onSelect={onSelect}
          />
        )}
      </section>

      <section className="card" aria-labelledby="fields-heading">
        <h2 id="fields-heading">Fields (validated geometry, acreage review)</h2>
        {fields.loading ? (
          <LoadingState label="Loading fields…" />
        ) : fields.error ? (
          <ErrorState message={fields.error} onRetry={fields.reload} />
        ) : (fields.data?.items.length ?? 0) === 0 ? (
          <p className="muted">No fields yet — add one or import a GeoJSON file.</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Ref</th>
                  <th scope="col">Field</th>
                  <th scope="col">Crop</th>
                  <th scope="col">Declared (ac)</th>
                  <th scope="col">Computed (ac)</th>
                  <th scope="col">Area check</th>
                  <th scope="col">Readiness</th>
                  <th scope="col">Season</th>
                  <th scope="col">State</th>
                  <th scope="col">Boundary</th>
                  <th scope="col">Data</th>
                  {canManage && <th scope="col">Manage</th>}
                </tr>
              </thead>
              <tbody>
                {(fields.data?.items ?? []).map((field) => (
                  <tr
                    key={field.id}
                    className={field.ref === selectedRef ? "selected" : ""}
                    onClick={() => onSelect(field.ref)}
                  >
                    <td>{field.ref}</td>
                    <td>{field.name}</td>
                    <td>{field.crop}</td>
                    <td className="num">{field.declared_area_ac}</td>
                    <td className="num">
                      {field.area_detail ? field.area_detail.computed_area_ac : "—"}
                    </td>
                    <td>
                      {field.area_detail ? (
                        <span
                          className={
                            field.area_detail.status === "REVIEW_REQUIRED"
                              ? "badge warn"
                              : "badge ok"
                          }
                        >
                          {field.area_detail.status === "REVIEW_REQUIRED"
                            ? `Review (${field.area_detail.difference_pct}%)`
                            : "Within tolerance"}
                        </span>
                      ) : (
                        "—"
                      )}
                      {field.overlap_with.length > 0 && (
                        <span className="badge warn">Overlap: {field.overlap_with.join(", ")}</span>
                      )}
                    </td>
                    <td>
                      {field.readiness ? (
                        <>
                          {field.readiness.status}
                          {field.readiness.moisture_pct !== null && (
                            <span className="muted">
                              {" "}
                              ({field.readiness.moisture_pct}% moisture)
                            </span>
                          )}
                        </>
                      ) : (
                        <span className="muted">UNKNOWN</span>
                      )}
                    </td>
                    <td>{field.season.ref}</td>
                    <td>{field.state}</td>
                    <td>
                      {field.has_geometry ? (
                        "GeoJSON"
                      ) : (
                        <span className="badge warn">None (tabular record)</span>
                      )}
                    </td>
                    <td>
                      <ProvenanceBadge provenance={field.provenance} />
                    </td>
                    {canManage && (
                      <td>
                        {field.state === "ACTIVE" ? (
                          <button
                            className="button small secondary"
                            type="button"
                            onClick={() =>
                              void apiSend(
                                `/api/v1/farm/fields/${field.ref}`,
                                "PATCH",
                                {
                                  state: "ARCHIVED",
                                  expected_version: field.state_version,
                                },
                              ).then(onChanged).catch((e) =>
                                setReadinessError(
                                  e instanceof ApiError
                                    ? `${e.message} (code: ${e.code})`
                                    : "Request failed.",
                                ),
                              )
                            }
                          >
                            Archive
                          </button>
                        ) : (
                          <button
                            className="button small"
                            type="button"
                            onClick={() =>
                              void apiSend(
                                `/api/v1/farm/fields/${field.ref}`,
                                "PATCH",
                                {
                                  state: "ACTIVE",
                                  expected_version: field.state_version,
                                  accept_overlap: true,
                                },
                              ).then(onChanged).catch((e) =>
                                setReadinessError(
                                  e instanceof ApiError
                                    ? `${e.message} (code: ${e.code})`
                                    : "Request failed.",
                                ),
                              )
                            }
                          >
                            Reactivate
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {canManage && (
          <form
            className="form-grid"
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const data = new FormData(form);
              const geometry = String(data.get("geometry") ?? "");
              void apiSend("/api/v1/farm/fields", "POST", {
                ref: String(data.get("ref") ?? ""),
                name: String(data.get("name") ?? ""),
                crop_code: String(data.get("crop") ?? "WHEAT"),
                season_ref: String(data.get("season") ?? seasons[0]?.ref ?? "SEASON_2027"),
                declared_area_ac: Number(data.get("declared") ?? 0),
                geometry: JSON.parse(geometry),
                crs: String(data.get("crs") || "EPSG:4326"),
              })
                .then(() => {
                  form.reset();
                  onChanged();
                })
                .catch((err) =>
                  setReadinessError(
                    err instanceof ApiError ? `${err.message} (code: ${err.code})` : "Request failed.",
                  ),
                );
            }}
          >
            <h3>Add a field (geometry validated, acreage computed)</h3>
            <label>
              Ref
              <input name="ref" required pattern="[A-Za-z0-9_-]+" />
            </label>
            <label>
              Name
              <input name="name" required />
            </label>
            <label>
              Crop
              <input name="crop" defaultValue="WHEAT" required />
            </label>
            <label>
              Season
              <select name="season" defaultValue={seasons[0]?.ref ?? "SEASON_2027"}>
                {seasons.map((s) => (
                  <option key={s.ref} value={s.ref}>
                    {s.ref} ({s.scope === "OWN" ? "own" : "shared demo"})
                  </option>
                ))}
              </select>
            </label>
            <label>
              Declared area (ac)
              <input name="declared" type="number" min="0.01" step="0.01" required />
            </label>
            <label className="wide">
              GeoJSON geometry (Polygon or MultiPolygon, WGS84)
              <textarea
                name="geometry"
                rows={4}
                required
                placeholder='{"type": "Polygon", "coordinates": [[[…]]]}'
              />
            </label>
            {readinessError && (
              <p className="form-error" role="alert">
                {readinessError}
              </p>
            )}
            <button className="button" type="submit">
              Add field
            </button>
          </form>
        )}

        {canManage && activeFields.length > 0 && (
          <form
            className="form-grid"
            onSubmit={(e) => {
              e.preventDefault();
              void submitReadiness();
            }}
          >
            <h3>Record crop readiness (human-confirmed)</h3>
            <label>
              Field
              <select
                value={readinessField || activeFields[0]?.ref}
                onChange={(e) => setReadinessField(e.target.value)}
              >
                {activeFields.map((f) => (
                  <option key={f.ref} value={f.ref}>
                    {f.ref} — {f.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Status
              <select value={readinessStatus} onChange={(e) => setReadinessStatus(e.target.value)}>
                <option value="READY">READY</option>
                <option value="NOT_READY">NOT_READY</option>
                <option value="UNKNOWN">UNKNOWN</option>
              </select>
            </label>
            <label>
              Moisture (%)
              <input
                type="number"
                min="0"
                max="100"
                step="0.1"
                value={readinessMoisture}
                onChange={(e) => setReadinessMoisture(e.target.value)}
                placeholder="optional"
              />
            </label>
            <button className="button" type="submit">
              Record readiness
            </button>
          </form>
        )}

        {canManage && (
          <form
            className="form-grid"
            onSubmit={(e) => {
              e.preventDefault();
              const data = new FormData(e.currentTarget);
              void apiSend("/api/v1/farm/seasons", "POST", {
                ref: String(data.get("season_ref") ?? ""),
                year: Number(data.get("season_year") ?? 0),
              })
                .then(() => (e.target as HTMLFormElement).reset())
                .then(onChanged)
                .catch((e2) =>
                  setReadinessError(
                    e2 instanceof ApiError
                      ? `${e2.message} (code: ${e2.code})`
                      : "Request failed.",
                  ),
                );
            }}
          >
            <h3>Add a season (your organization's own)</h3>
            <label>
              Season ref
              <input name="season_ref" required pattern="[A-Za-z0-9_-]+" />
            </label>
            <label>
              Year
              <input name="season_year" type="number" min="2000" max="2100" required />
            </label>
            <button className="button" type="submit">
              Add season
            </button>
          </form>
        )}

        {canExport && (
          <p>
            <a className="button small" href="/api/v1/farm/export.csv">
              Export fields (CSV)
            </a>
          </p>
        )}
      </section>
    </>
  );
}
