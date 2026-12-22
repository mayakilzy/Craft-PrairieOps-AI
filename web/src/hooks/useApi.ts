import { useCallback, useEffect, useState } from "react";
import { ApiError, apiGet } from "../api/client";

interface ApiState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

/** Fetch JSON from the API with shared loading/error handling. */
export function useApi<T>(path: string) {
  const [state, setState] = useState<ApiState<T>>({
    data: null,
    loading: true,
    error: null,
  });
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    let cancelled = false;
    apiGet<T>(path)
      .then((data) => {
        if (!cancelled) setState({ data, loading: false, error: null });
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        const message =
          e instanceof ApiError
            ? `${e.message} (code: ${e.code})`
            : "Unexpected error while contacting the API.";
        setState({ data: null, loading: false, error: message });
      });
    return () => {
      cancelled = true;
    };
  }, [path, nonce]);

  const reload = useCallback(() => {
    setState({ data: null, loading: true, error: null });
    setNonce((n) => n + 1);
  }, []);

  return { ...state, reload };
}
