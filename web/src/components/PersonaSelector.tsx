import { useApi } from "../hooks/useApi";
import type { PersonasResponse } from "../api/types";
import { LoadingState } from "./LoadingState";
import { ErrorState } from "./ErrorState";

const STORAGE_KEY = "prairieops.demo.persona";

/**
 * Demo persona selector — explicitly NOT production authentication (P01).
 * Chooses which synthetic demo persona the shell displays; no session,
 * no tokens, no authorization is implied.
 */
export function PersonaSelector() {
  const { data, loading, error, reload } = useApi<PersonasResponse>(
    "/api/v1/demo/personas",
  );

  const selected = localStorage.getItem(STORAGE_KEY) ?? "";
  const current = data?.items.find((p) => p.ref === selected);

  return (
    <div className="persona-selector">
      <label htmlFor="persona-select" className="persona-label">
        Demo persona{" "}
        <span className="muted">(not production authentication — P01)</span>
      </label>
      {loading ? (
        <LoadingState label="Loading personas…" />
      ) : error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : (
        <>
          <select
            id="persona-select"
            value={selected}
            onChange={(e) => localStorage.setItem(STORAGE_KEY, e.target.value)}
          >
            <option value="">— select a demo persona —</option>
            {data?.items.map((persona) => (
              <option key={persona.ref} value={persona.ref}>
                {persona.display_name}
              </option>
            ))}
          </select>
          {current && (
            <p className="persona-context" data-testid="persona-context">
              {current.memberships
                .map((m) => `${m.org_name} · ${m.role.replaceAll("_", " ").toLowerCase()}`)
                .join(" | ")}
            </p>
          )}
        </>
      )}
    </div>
  );
}
