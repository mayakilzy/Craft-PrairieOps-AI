import type { ReactNode } from "react";

/** Honest denial state: explains which permission is missing.
 *  The server is the enforcer; this is only the visible consequence. */
export function PermissionDenied({
  title = "Not permitted",
  permission,
  children,
}: {
  title?: string;
  permission?: string;
  children?: ReactNode;
}) {
  return (
    <div className="card denied-card" role="alert">
      <h2>{title}</h2>
      {permission && (
        <p className="muted">
          Missing permission: <code>{permission}</code> — your role does not
          grant it. Access is enforced server-side; nothing is hidden only in
          the UI.
        </p>
      )}
      {children}
    </div>
  );
}
