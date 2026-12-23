import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { ApiError } from "../api/client";

/** Demo sign-in: persona picker (demo mode) + password. Real auth arrives
 *  with a configured identity provider outside the demo scope. */
export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [ref, setRef] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(ref.trim(), password);
      navigate("/", { replace: true });
    } catch (e) {
      setError(
        e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Sign-in failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="portal login-page">
      <header className="portal-head">
        <h1>Sign in</h1>
        <p>
          Session-based demo authentication. All personas are SYNTHETIC demo
          users; outside demo mode their sign-in is disabled.
        </p>
      </header>
      <form className="card login-form" onSubmit={onSubmit}>
        <label htmlFor="login-ref">
          Persona (user ref)
          <input
            id="login-ref"
            name="ref"
            autoComplete="username"
            placeholder="U_FARM_A_OWNER"
            value={ref}
            onChange={(e) => setRef(e.target.value)}
            required
          />
        </label>
        <label htmlFor="login-password">
          Password
          <input
            id="login-password"
            name="password"
            type="password"
            autoComplete="current-password"
            placeholder="demo-<USER_REF>"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>
        <p className="muted login-hint">
          Demo-only credentials: the password is <code>demo-&lt;USER_REF&gt;</code>{" "}
          (for example <code>demo-U_FARM_A_OWNER</code>). This is not production
          identity handling.
        </p>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="primary" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
