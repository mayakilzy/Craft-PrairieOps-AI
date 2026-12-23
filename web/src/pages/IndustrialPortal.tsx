import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { ApiError, apiGet } from "../api/client";
import type { ConsentGrantItem } from "../api/types";
import { EmptyState } from "../components/EmptyState";

/** Industrial portal shell page + P01 consented (shared-with-us) panel. */
export function IndustrialPortal() {
  const { me } = useAuth();
  const canSeeShared = me?.permissions.includes("consented.read") ?? false;

  return (
    <div className="portal">
      <header className="portal-head">
        <h1>Industrial portal</h1>
        <p>
          Coordination and intelligence for equipment dealers, service
          providers and manufacturers operating across the Prairie region.
        </p>
      </header>

      {me && canSeeShared ? (
        <ReceivedGrantsPanel />
      ) : (
        <p className="muted">
          Shared farm data appears here when a farm grants your organization
          explicit, scoped access. No farm data is visible without one.
        </p>
      )}

      <EmptyState
        title="Industrial features are not built yet"
        description="The industrial loop will connect farms and providers with scoped, consent-based service requests. Until then this page shows exactly what is planned and nothing that fakes it."
        upcoming={[
          { phase: "P07", title: "Industrial service loop", description: "Request/offer/accept/status lifecycle with consented, scoped sharing." },
          { phase: "P08", title: "Industrial intelligence", description: "Provider capacity, triage, service metrics and simulation-based equipment analysis." },
        ]}
      />
    </div>
  );
}

/** Recipient-side consent panel: what was shared with this organization. */
function ReceivedGrantsPanel() {
  const [grants, setGrants] = useState<ConsentGrantItem[] | null>(null);
  const [open, setOpen] = useState<{ ref: string; items: ConsentGrantItem["items"] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(() => {
    return apiGet<{ items: ConsentGrantItem[] }>("/api/v1/governance/consent/received")
      .then((d) => {
        setError(null);
        setGrants(d.items);
      })
      .catch((e) =>
        setError(
          e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed.",
        ),
      );
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function viewShared(grantId: string) {
    setError(null);
    try {
      const data = await apiGet<ConsentGrantItem>(
        `/api/v1/governance/consent/${grantId}/data`,
      );
      setOpen({ ref: grantId, items: data.items ?? [] });
    } catch (e) {
      // Protected content is cleared, and the list is revalidated so the
      // displayed status updates (e.g. a grant that expired or was
      // revoked since the page loaded) — no polling needed. The reason
      // is shown after the revalidation so it is not cleared by it.
      setOpen({ ref: grantId, items: [] });
      await reload();
      setError(
        e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed.",
      );
    }
  }

  return (
    <section className="card" aria-labelledby="received-heading">
      <h2 id="received-heading">Shared with your organization</h2>
      <p className="muted">
        Only grants explicitly addressed to you. Each view is the sanitized
        minimum — field reference, name, crop, area — never the raw farm
        twin, and revoked or expired grants show nothing.
      </p>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {grants === null ? (
        <p className="muted">Loading grants…</p>
      ) : grants.length === 0 ? (
        <p className="muted">
          No farm has shared data with you yet. Sharing starts with the
          farm's explicit grant.
        </p>
      ) : (
        <>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">From</th>
                  <th scope="col">Purpose</th>
                  <th scope="col">Scope</th>
                  <th scope="col">Expires</th>
                  <th scope="col">Status</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {grants.map((g) => (
                  <tr key={g.id}>
                    <td>{g.owner_org.name}</td>
                    <td>{g.purpose}</td>
                    <td>
                      {g.data_scope
                        ? `${g.data_scope.field_refs.join(", ")} · ${g.data_scope.categories.join(", ")}`
                        : "—"}
                    </td>
                    <td>{g.expires_at ? g.expires_at.slice(0, 10) : "never"}</td>
                    <td>
                      <span className={`badge status-${g.status.toLowerCase()}`}>
                        {g.status}
                      </span>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="small"
                        onClick={() => void viewShared(g.id)}
                      >
                        View shared data
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {open && (
            <div className="shared-view">
              <h3>Shared projection</h3>
              {open.items && open.items.length > 0 ? (
                <ul>
                  {open.items.map((i) => (
                    <li key={i.field_ref}>
                      <strong>{i.field_ref}</strong> — {i.name ? `${i.name} · ` : ""}
                      {i.crop} · {i.declared_area_ac} ac
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted">Nothing is exposed for this grant right now.</p>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
