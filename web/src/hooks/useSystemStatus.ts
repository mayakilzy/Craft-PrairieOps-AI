import { useCallback, useEffect, useState } from "react";
import { apiGet } from "../api/client";
import type { Health, Ready } from "../api/types";

export type ReadyState =
  | { kind: "ok"; data: Ready }
  | { kind: "not_ready"; code: string; message: string }
  | { kind: "unreachable" }
  | { kind: "loading" };

interface SystemStatus {
  health: Health | null;
  ready: ReadyState;
  loading: boolean;
  reload: () => void;
}

/** Combined health + readiness probe for the status indicator and card. */
export function useSystemStatus(): SystemStatus {
  const [health, setHealth] = useState<Health | null>(null);
  const [ready, setReady] = useState<ReadyState>({ kind: "loading" });
  const [loading, setLoading] = useState(true);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const run = async () => {
      let currentHealth: Health | null;
      try {
        currentHealth = await apiGet<Health>("/api/v1/health");
      } catch {
        currentHealth = null;
      }
      if (cancelled) return;
      setHealth(currentHealth);
      if (!currentHealth) {
        setReady({ kind: "unreachable" });
        setLoading(false);
        return;
      }
      try {
        const r = await apiGet<Ready>("/api/v1/ready");
        if (!cancelled) setReady({ kind: "ok", data: r });
      } catch (e) {
        if (cancelled) return;
        const code = (e as { code?: string }).code;
        const message = (e as { message?: string }).message;
        setReady(
          code === "not_ready"
            ? { kind: "not_ready", code, message: message ?? "Not ready." }
            : { kind: "unreachable" },
        );
      }
      if (!cancelled) setLoading(false);
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [nonce]);

  const reload = useCallback(() => {
    setLoading(true);
    setReady({ kind: "loading" });
    setNonce((n) => n + 1);
  }, []);

  return { health, ready, loading, reload };
}
