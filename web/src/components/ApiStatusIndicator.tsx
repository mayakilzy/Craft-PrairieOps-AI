import { useSystemStatus } from "../hooks/useSystemStatus";

/** Compact API status pill for the shell header. */
export function ApiStatusIndicator() {
  const { health, ready, loading, reload } = useSystemStatus();

  let cls = "status-neutral";
  let label = "API: checking…";
  let title = "Waiting for the API health probe.";

  if (!loading) {
    if (health && ready.kind === "ok") {
      cls = "status-ok";
      label = `API ${health.version} · ready`;
      title = `Health OK · database ready · migration ${ready.data.database.revision}`;
    } else if (health && ready.kind === "not_ready") {
      cls = "status-warn";
      label = `API ${health.version} · not ready`;
      title = ready.message;
    } else if (health) {
      cls = "status-warn";
      label = `API ${health.version} · degraded`;
      title = "API process is up but readiness could not be confirmed.";
    } else {
      cls = "status-down";
      label = "API unreachable";
      title = "The API could not be reached. Is the backend running?";
    }
  }

  return (
    <button
      type="button"
      className={`api-status ${cls}`}
      onClick={reload}
      title={`${title} (click to re-check)`}
    >
      <span className="status-dot" aria-hidden="true" />
      {label}
    </button>
  );
}
