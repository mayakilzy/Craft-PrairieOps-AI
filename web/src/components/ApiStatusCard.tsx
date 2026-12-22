import { useSystemStatus } from "../hooks/useSystemStatus";
import { LoadingState } from "./LoadingState";

/** Detailed health/readiness panel: process, database, migrations, seed. */
export function ApiStatusCard() {
  const { health, ready, loading, reload } = useSystemStatus();

  return (
    <section className="card" aria-labelledby="status-heading">
      <div className="card-head">
        <h2 id="status-heading">System status</h2>
        <button type="button" className="btn" onClick={reload}>
          Refresh
        </button>
      </div>
      {loading ? (
        <LoadingState label="Probing API health and readiness…" />
      ) : !health ? (
        <div className="state state-error" role="alert">
          <span className="state-title">API unreachable</span>
          <span>
            The backend is not responding. Start it with{" "}
            <code>bash scripts/dev.sh</code> and retry.
          </span>
        </div>
      ) : (
        <dl className="status-grid">
          <div>
            <dt>API</dt>
            <dd>
              {health.status} · v{health.version} · env {health.env}
            </dd>
          </div>
          <div>
            <dt>Process uptime</dt>
            <dd>{health.uptime_seconds.toFixed(1)} s</dd>
          </div>
          <div>
            <dt>Database</dt>
            <dd>
              {ready.kind === "ok"
                ? `reachable · migrations ${ready.data.database.migrations} (${ready.data.database.revision})`
                : ready.kind === "not_ready"
                  ? `not ready — ${ready.message}`
                  : "unknown"}
            </dd>
          </div>
          <div>
            <dt>Demo seed</dt>
            <dd>
              {ready.kind === "ok" && ready.data.seed.seeded
                ? `seeded ${ready.data.seed.counts ? Object.entries(ready.data.seed.counts).map(([k, v]) => `${k}: ${v}`).join(" · ") : ""}`
                : "not seeded"}
            </dd>
          </div>
          <div>
            <dt>Demo mode</dt>
            <dd>{health.demo_mode ? "enabled (persona selector + demo reset available)" : "disabled"}</dd>
          </div>
        </dl>
      )}
    </section>
  );
}
