import { useApi } from "../hooks/useApi";
import type { FieldsResponse } from "../api/types";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { LoadingState } from "../components/LoadingState";
import { ProvenanceBadge } from "../components/ProvenanceBadge";

/** Farm portal shell page: roadmap empty state + real seeded records. */
export function FarmPortal() {
  const { data, loading, error, reload } = useApi<FieldsResponse>(
    "/api/v1/farm/fields",
  );

  return (
    <div className="portal">
      <header className="portal-head">
        <h1>Farm portal</h1>
        <p>
          Farm-level intelligence for Saskatchewan grain, oilseed and pulse
          operations. The portal is under construction; this phase provides the
          shell, navigation and the first persisted demo records.
        </p>
      </header>

      <EmptyState
        title="Farm intelligence features are not built yet"
        description="Nothing here pretends to work: every farm feature below arrives in a later phase of the roadmap, and this page will link to it as soon as it is real."
        upcoming={[
          { phase: "P01", title: "Identity, governance & consent", description: "Sign-in, tenant scoping, roles and consent lifecycle." },
          { phase: "P02", title: "Farm digital twin", description: "Fields with validated geometry, seasons, resources and imports." },
          { phase: "P03", title: "Signals & prediction", description: "Explicit public/synthetic adapters, freshness and readiness rules." },
          { phase: "P04", title: "Harvest optimizer", description: "Feasible harvest schedules from real inputs and constraints." },
          { phase: "P05", title: "Economics & decisions", description: "Expected cost, sensitivity, plan approvals and outcome ledger." },
          { phase: "P06", title: "Complete farm portal", description: "End-to-end farm manager flow, responsive and offline-safe." },
        ]}
      />

      <section className="card" aria-labelledby="seeded-heading">
        <h2 id="seeded-heading">Seeded demo records</h2>
        <p className="muted">
          Live read from the database (<code>GET /api/v1/farm/fields</code>). All
          records are SYNTHETIC, seeded from{" "}
          <code>master-plan/fixtures/seed_scenario.json</code>. Geometry is stored
          as GeoJSON; spatial validation arrives in P02.
        </p>
        {loading ? (
          <LoadingState label="Loading fields…" />
        ) : error ? (
          <ErrorState message={error} onRetry={reload} />
        ) : data && data.items.length > 0 ? (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Field</th>
                  <th scope="col">Crop</th>
                  <th scope="col">Area (ac)</th>
                  <th scope="col">Owner</th>
                  <th scope="col">Season</th>
                  <th scope="col">Data</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((field) => (
                  <tr key={field.id}>
                    <td>{field.name}</td>
                    <td>{field.crop}</td>
                    <td className="num">{field.declared_area_ac}</td>
                    <td>{field.owner_org.name}</td>
                    <td>{field.season.ref}</td>
                    <td>
                      <ProvenanceBadge provenance={field.provenance} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p>No seeded fields found. Run the seed script and refresh.</p>
        )}
      </section>
    </div>
  );
}
