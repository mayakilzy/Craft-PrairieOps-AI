import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { UNAUTHORIZED_EVENT, ApiError, apiGet, apiSend } from "../api/client";
import type { Me } from "../api/types";

interface AuthState {
  me: Me | null;
  loading: boolean;
  /** True right after the API answered 401 — session missing or expired. */
  sessionExpired: boolean;
  login: (ref: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  switchOrg: (orgRef: string) => Promise<void>;
  clearSessionExpired: () => void;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

/**
 * Session context backed by the real cookie session on the server.
 * The SPA never decides access itself — /auth/me is the source of truth.
 * Any 401 (client.ts dispatches UNAUTHORIZED_EVENT) clears the identity
 * so protected views unmount or reset instead of showing stale data
 * (review-01 Task 4).
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const [sessionExpired, setSessionExpired] = useState(false);
  /** Guards against stale responses overwriting newer state. */
  const requestSeq = useRef(0);

  const refresh = useCallback(() => {
    const seq = ++requestSeq.current;
    return apiGet<Me>("/api/v1/auth/me")
      .then((data) => {
        if (seq !== requestSeq.current) return; // a newer call already won
        setMe(data);
        setSessionExpired(false);
      })
      .catch((e) => {
        if (seq !== requestSeq.current) return;
        setMe(null);
        if (e instanceof ApiError && e.status === 401) setSessionExpired(true);
      })
      .finally(() => {
        if (seq === requestSeq.current) setLoading(false);
      });
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // A 401 from any view: drop the identity, which unmounts protected
  // panels and redirects guarded routes to the sign-in page.
  useEffect(() => {
    const onUnauthorized = () => {
      void refresh();
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [refresh]);

  const login = useCallback(
    async (ref: string, password: string) => {
      await apiSend<never>("/api/v1/auth/login", "POST", { ref, password });
      await refresh();
    },
    [refresh],
  );

  const logout = useCallback(async () => {
    try {
      await apiSend<never>("/api/v1/auth/logout", "POST");
    } finally {
      requestSeq.current++; // invalidate any in-flight /auth/me
      setMe(null);
    }
  }, []);

  const switchOrg = useCallback(
    async (orgRef: string) => {
      await apiSend<never>("/api/v1/auth/switch-org", "POST", { org_id: orgRef });
      await refresh();
    },
    [refresh],
  );

  const value = useMemo<AuthState>(
    () => ({
      me,
      loading,
      sessionExpired,
      login,
      logout,
      switchOrg,
      clearSessionExpired: () => setSessionExpired(false),
      refresh,
    }),
    [me, loading, sessionExpired, login, logout, switchOrg, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
