import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { ApiError, apiGet, apiSend } from "../api/client";
import type {
  AuditItem,
  ConsentGrantItem,
  DataRequestItem,
  FieldsResponse,
  MemberItem,
} from "../api/types";
import { PermissionDenied } from "../components/PermissionDenied";

/**
 * Governance portal (P01): consent lifecycle, team, audit and data requests.
 * Everything is scoped to the signed-in organization; the server enforces
 * permissions and this page renders whatever the role may actually see.
 */
export function GovernancePage() {
  const { me } = useAuth();
  if (!me) return null;
  const can = (p: string) => me.permissions.includes(p);

  return (
    <div className="portal">
      <header className="portal-head">
        <h1>Governance</h1>
        <p>
          Organization <strong>{me.org.name}</strong> ({me.org.ref}) · signed in as{" "}
          {me.user.display_name} · role <code>{me.role}</code>. Consent,
          team, audit and data requests below are all enforced server-side.
        </p>
      </header>

      {can("consent.read") ? (
        <ConsentSection />
      ) : (
        <PermissionDenied title="Consent grants" permission="consent.read">
          <p className="muted">
            Managing sharing grants is reserved to owner and manager roles of
            farm organizations.
          </p>
        </PermissionDenied>
      )}

      <TeamSection />
      {can("audit.read") ? (
        <AuditSection />
      ) : (
        <PermissionDenied title="Audit trail" permission="audit.read" />
      )}
      {can("requests.read") ? <RequestsSection /> : <PermissionDenied title="Data requests" permission="requests.read" />}
    </div>
  );
}

/* ------------------------------------------------------------------ */

function StatusBadge({ status }: { status: string }) {
  return <span className={`badge status-${status.toLowerCase()}`}>{status}</span>;
}

function errText(e: unknown): string {
  return e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed.";
}

function ConsentSection() {
  const { refresh } = useAuth();
  const [grants, setGrants] = useState<ConsentGrantItem[] | null>(null);
  const [fields, setFields] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [viewed, setViewed] = useState<{ ref: string; items: ConsentGrantItem["items"] } | null>(null);

  const [form, setForm] = useState({
    recipient: "IND_A",
    purpose: "SERVICE",
    fieldRef: "F1",
    category: "request_summary",
    days: "90",
  });

  const reload = useCallback(() => {
    return Promise.all([
      apiGet<{ items: ConsentGrantItem[] }>("/api/v1/governance/consent"),
      apiGet<FieldsResponse>("/api/v1/farm/fields"),
    ])
      .then(([g, f]) => {
        setError(null);
        setGrants(g.items);
        setFields(f.items.map((i) => i.ref));
      })
      .catch((e) => setError(errText(e)));
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function createGrant(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    const expires = new Date(Date.now() + Number(form.days) * 86_400_000)
      .toISOString();
    try {
      await apiSend<never>(
        "/api/v1/governance/consent",
        "POST",
        {
          purpose: form.purpose,
          recipient_org_ref: form.purpose === "SERVICE" ? form.recipient : null,
          field_refs: [form.fieldRef],
          categories: [form.category],
          expires_at: expires,
        },
        `web-${Date.now()}`,
      );
      setNotice("Grant recorded. Sharing starts immediately and can be revoked any time.");
      await reload();
    } catch (e) {
      setError(errText(e));
    }
  }

  async function revoke(grant: ConsentGrantItem) {
    setError(null);
    setNotice(null);
    try {
      await apiSend<never>(
        `/api/v1/governance/consent/${grant.id}/revoke`,
        "POST",
        { expected_version: grant.state_version },
        `web-revoke-${grant.id}`,
      );
      setNotice("Grant revoked — the recipient's shared view is invalid immediately.");
      await reload();
      await refresh();
    } catch (e) {
      setError(errText(e));
      await reload(); // e.g. stale version: show the fresh state
    }
  }

  async function viewShared(grant: ConsentGrantItem) {
    setError(null);
    try {
      const data = await apiGet<ConsentGrantItem>(
        `/api/v1/governance/consent/${grant.id}/data`,
      );
      setViewed({ ref: grant.id, items: data.items ?? [] });
    } catch (e) {
      setViewed({ ref: grant.id, items: [] });
      setError(errText(e));
    }
  }

  return (
    <section className="card" aria-labelledby="consent-heading">
      <h2 id="consent-heading">Consent grants (sharing)</h2>
      <p className="muted">
        Default deny: a provider only sees farm data through an explicit,
        scoped, revocable grant. Aggregation and training are separate
        purposes and never implied by a service grant.
      </p>

      <form className="inline-form" onSubmit={createGrant}>
        <label>
          Recipient
          <select
            value={form.recipient}
            onChange={(e) => setForm({ ...form, recipient: e.target.value })}
          >
            <option value="IND_A">Demo Service &amp; Equipment A</option>
            <option value="IND_B">Demo Manufacturing B</option>
          </select>
        </label>
        <label>
          Purpose
          <select
            value={form.purpose}
            onChange={(e) => setForm({ ...form, purpose: e.target.value })}
          >
            <option value="SERVICE">Service request (scoped)</option>
            <option value="REGIONAL_AGG">Regional aggregation</option>
            <option value="TRAINING">Model training</option>
          </select>
        </label>
        <label>
          Field
          <select
            value={form.fieldRef}
            onChange={(e) => setForm({ ...form, fieldRef: e.target.value })}
          >
            {fields.map((f) => (
              <option key={f} value={f}>
                {f}
              </option>
            ))}
          </select>
        </label>
        <label>
          Scope category
          <select
            value={form.category}
            onChange={(e) => setForm({ ...form, category: e.target.value })}
          >
            <option value="request_summary">request_summary</option>
            <option value="field_summary">field_summary</option>
          </select>
        </label>
        <label>
          Expires in (days)
          <input
            type="number"
            min={1}
            max={365}
            value={form.days}
            onChange={(e) => setForm({ ...form, days: e.target.value })}
          />
        </label>
        <button type="submit" className="primary">
          Grant consent
        </button>
      </form>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="form-notice" role="status">
          {notice}
        </p>
      )}

      {grants === null ? (
        <p className="muted">Loading grants…</p>
      ) : grants.length === 0 ? (
        <p className="muted">
          No grants yet — your farm data is shared with nobody by default.
        </p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Recipient</th>
                <th scope="col">Purpose</th>
                <th scope="col">Scope</th>
                <th scope="col">Expires</th>
                <th scope="col">Status</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {grants.map((g) => (
                <tr key={g.id}>
                  <td>{g.recipient_org ? g.recipient_org.name : "—"}</td>
                  <td>{g.purpose}</td>
                  <td>
                    {g.data_scope
                      ? `${g.data_scope.field_refs.join(", ")} · ${g.data_scope.categories.join(", ")}`
                      : "—"}
                  </td>
                  <td>{g.expires_at ? g.expires_at.slice(0, 10) : "never"}</td>
                  <td>
                    <StatusBadge status={g.status} />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="small"
                      onClick={() => void viewShared(g)}
                    >
                      View shared
                    </button>{" "}
                    {g.status === "ACTIVE" && (
                      <button type="button" className="small danger" onClick={() => void revoke(g)}>
                        Revoke
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {viewed && (
        <div className="shared-view">
          <h3>Shared projection (grant {viewed.ref.slice(0, 8)}…)</h3>
          {viewed.items && viewed.items.length > 0 ? (
            <ul>
              {viewed.items.map((i) => (
                <li key={i.field_ref}>
                  <strong>{i.field_ref}</strong> — {i.name ? `${i.name} · ` : ""}
                  {i.crop} · {i.declared_area_ac} ac (minimum fields only; no geometry)
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">Nothing is exposed for this grant right now.</p>
          )}
        </div>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ */

const ROLE_OPTIONS: Record<string, string[]> = {
  FARM: ["FARM_OWNER", "FARM_MANAGER", "FARM_OPERATOR", "FARM_ADVISOR"],
  INDUSTRIAL: ["INDUSTRIAL_ADMIN", "SERVICE_DISPATCHER", "MANUFACTURER_ANALYST"],
  REGIONAL: ["REGIONAL_ADMIN", "REGIONAL_ANALYST"],
  SYSTEM: ["PLATFORM_ADMIN"],
};

function TeamSection() {
  const { me } = useAuth();
  const canManage = me!.permissions.includes("team.manage");
  const [members, setMembers] = useState<MemberItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [addForm, setAddForm] = useState({ userRef: "", role: ROLE_OPTIONS[me!.org.type]?.[0] ?? "" });

  const reload = useCallback(() => {
    return apiGet<{ items: MemberItem[] }>("/api/v1/governance/members")
      .then((d) => {
        setError(null);
        setMembers(d.items);
      })
      .catch((e) => setError(errText(e)));
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function addMember(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    try {
      await apiSend<never>("/api/v1/governance/members", "POST", {
        user_ref: addForm.userRef.trim(),
        role: addForm.role,
      });
      setNotice(`Added ${addForm.userRef.trim()} as ${addForm.role}.`);
      setAddForm({ ...addForm, userRef: "" });
      await reload();
    } catch (e) {
      setError(errText(e));
    }
  }

  async function updateMember(member: MemberItem, patch: { role?: string; is_active?: boolean }) {
    setError(null);
    setNotice(null);
    try {
      await apiSend<never>(
        `/api/v1/governance/members/${member.membership_id}`,
        "PATCH",
        patch,
      );
      setNotice(
        patch.is_active === false
          ? `Disabled ${member.user_ref} in ${me!.org.ref}.`
          : `Updated ${member.user_ref}.`,
      );
      await reload();
    } catch (e) {
      setError(errText(e));
    }
  }

  const roleOptions = useMemo(() => ROLE_OPTIONS[me!.org.type] ?? [], [me]);

  return (
    <section className="card" aria-labelledby="team-heading">
      <h2 id="team-heading">Team — {me!.org.name}</h2>
      <p className="muted">
        Synthetic members only: no email invitations are sent. Roles are
        restricted to this organization type, and nobody can change their own
        membership (no self-promotion).
      </p>

      {canManage && (
        <form className="inline-form" onSubmit={addMember}>
          <label>
            Existing user ref
            <input
              value={addForm.userRef}
              placeholder="U_IND_B_ADMIN"
              onChange={(e) => setAddForm({ ...addForm, userRef: e.target.value })}
              required
            />
          </label>
          <label>
            Role
            <select
              value={addForm.role}
              onChange={(e) => setAddForm({ ...addForm, role: e.target.value })}
            >
              {roleOptions.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="primary">
            Add member
          </button>
        </form>
      )}

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="form-notice" role="status">
          {notice}
        </p>
      )}

      {members === null ? (
        <p className="muted">Loading members…</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">User</th>
                <th scope="col">Role</th>
                <th scope="col">Status</th>
                {canManage && <th scope="col">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.membership_id}>
                  <td>
                    {m.user_ref}
                    {m.user_ref === me!.user.ref && <span className="muted"> (you)</span>}
                  </td>
                  <td>{m.role}</td>
                  <td>{m.is_active ? "active" : "disabled"}</td>
                  {canManage && (
                    <td>
                      {m.user_ref !== me!.user.ref && (
                        <select
                          aria-label={`Role for ${m.user_ref}`}
                          value={m.role}
                          onChange={(e) => void updateMember(m, { role: e.target.value })}
                          className="small"
                        >
                          {roleOptions.map((r) => (
                            <option key={r} value={r}>
                              {r}
                            </option>
                          ))}
                        </select>
                      )}
                      {m.user_ref !== me!.user.ref && m.is_active && (
                        <button
                          type="button"
                          className="small danger"
                          onClick={() => void updateMember(m, { is_active: false })}
                        >
                          Disable
                        </button>
                      )}
                      {m.user_ref !== me!.user.ref && !m.is_active && (
                        <button
                          type="button"
                          className="small"
                          onClick={() => void updateMember(m, { is_active: true })}
                        >
                          Re-enable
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
    </section>
  );
}

/* ------------------------------------------------------------------ */

function AuditSection() {
  const [items, setItems] = useState<AuditItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiGet<{ items: AuditItem[] }>("/api/v1/governance/audit")
      .then((d) => setItems(d.items))
      .catch((e) => setError(errText(e)));
  }, []);

  return (
    <section className="card" aria-labelledby="audit-heading">
      <h2 id="audit-heading">Audit trail (this organization)</h2>
      <p className="muted">
        Minimal, redacted records of who did what, when — scoped to your
        organization only. Nothing about other tenants appears here.
      </p>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {items === null ? (
        <p className="muted">Loading events…</p>
      ) : items.length === 0 ? (
        <p className="muted">No events recorded yet.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">When (UTC)</th>
                <th scope="col">Actor</th>
                <th scope="col">Action</th>
                <th scope="col">Target</th>
                <th scope="col">Correlation</th>
              </tr>
            </thead>
            <tbody>
              {items.map((e) => (
                <tr key={`${e.occurred_at}-${e.correlation_id}-${e.action}`}>
                  <td>{e.occurred_at.replace("T", " ").slice(0, 19)}</td>
                  <td>{e.actor_user_ref ?? "system"}</td>
                  <td>
                    <code>{e.action}</code>
                  </td>
                  <td>
                    {e.target_type ? `${e.target_type}` : "—"}
                  </td>
                  <td>
                    <code>{e.correlation_id.slice(0, 8)}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ */

function RequestsSection() {
  const { refresh } = useAuth();
  const [items, setItems] = useState<DataRequestItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const reload = useCallback(() => {
    return apiGet<{ items: DataRequestItem[] }>("/api/v1/governance/requests")
      .then((d) => {
        setError(null);
        setItems(d.items);
      })
      .catch((e) => setError(errText(e)));
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function record(kind: "export" | "deletion") {
    setError(null);
    setNotice(null);
    try {
      await apiSend<never>(`/api/v1/governance/requests/${kind}`, "POST", {});
      setNotice(
        `${kind === "export" ? "Export" : "Deletion"} request recorded as PENDING — this states the owner's intent, it does not claim the action was performed.`,
      );
      await reload();
      await refresh();
    } catch (e) {
      setError(errText(e));
    }
  }

  return (
    <section className="card" aria-labelledby="requests-heading">
      <h2 id="requests-heading">Data requests (owner rights)</h2>
      <p className="muted">
        Recorded as PENDING bookkeeping — the demo never claims completed
        erasure or delivery.{" "}
        <span className="muted">No real data subject or regulator flow.</span>
      </p>
      <p>
        <button type="button" className="small" onClick={() => void record("export")}>
          Record export request
        </button>{" "}
        <button type="button" className="small" onClick={() => void record("deletion")}>
          Record deletion request
        </button>
      </p>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="form-notice" role="status">
          {notice}
        </p>
      )}
      {items === null ? (
        <p className="muted">Loading requests…</p>
      ) : items.length === 0 ? (
        <p className="muted">No requests recorded.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Kind</th>
                <th scope="col">State</th>
                <th scope="col">Requested at</th>
              </tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.id}>
                  <td>{r.kind}</td>
                  <td>
                    <StatusBadge status={r.state} />
                  </td>
                  <td>{r.requested_at.replace("T", " ").slice(0, 19)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
