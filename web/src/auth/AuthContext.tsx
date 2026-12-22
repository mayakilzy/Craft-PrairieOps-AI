import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ApiError, apiGet, apiSend } from "../api/client";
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
 * The SPA never decides access itself — /auth/me is the source of truth;
 * a 401 anywhere surfaces as sessionExpired so the shell can react.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const [sessionExpired, setSessionExpired] = useState(false);

  const refresh = useCallback(() => {
    return apiGet<Me>("/api/v1/auth/me")
      .then((data) => {
        setMe(data);
        setSessionExpired(false);
      })
      .catch((e) => {
        setMe(null);
        if (e instanceof ApiError && e.status === 401) setSessionExpired(true);
      })
      .finally(() => {
        setLoading(false);
      });
  }, []);

  useEffect(() => {
    void refresh();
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
