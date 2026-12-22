import { useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { ApiError } from "../api/client";

/** Signed-in user chip: identity, active org + role, org switcher, logout.
 *  The switcher lists only the user's own memberships (server-enforced). */
export function UserMenu() {
  const { me, logout, switchOrg } = useAuth();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!me) return null;

  async function onSwitch(orgRef: string) {
    setError(null);
    try {
      await switchOrg(orgRef);
      setOpen(false);
    } catch (e) {
      setError(
        e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Switch failed.",
      );
    }
  }

  return (
    <div className="user-menu">
      <button
        type="button"
        className="user-chip"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="user-name">{me.user.display_name}</span>
        <span className="user-org">
          {me.org.ref} · {me.role}
        </span>
      </button>
      {open && (
        <div className="user-dropdown" role="menu">
          <p className="dropdown-title">Switch organization (memberships only)</p>
          <ul>
            {me.memberships.map((m) => (
              <li key={m.org_ref}>
                <button
                  type="button"
                  role="menuitem"
                  className={m.active ? "dropdown-item active-org" : "dropdown-item"}
                  onClick={() => (m.active ? setOpen(false) : void onSwitch(m.org_ref))}
                >
                  {m.org_name} — {m.role}
                  {m.active ? " ✓" : ""}
                </button>
              </li>
            ))}
          </ul>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <button type="button" role="menuitem" className="dropdown-item" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      )}
    </div>
  );
}
