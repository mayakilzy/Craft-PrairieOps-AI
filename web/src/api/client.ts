// Small typed fetch wrapper. Same-origin /api calls work against the Vite
// dev proxy (development) and the FastAPI-served build (production).
//
// Session cookie auth: every state-changing request must echo the CSRF
// double-submit token (readable cookie prairieops_csrf) in the header.

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public correlationId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function readCookie(name: string): string | null {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

function toError(status: number, body: unknown): ApiError {
  const err = (body as { error?: { code?: string; message?: string; correlation_id?: string } })
    ?.error;
  return new ApiError(
    status,
    err?.code ?? "unknown_error",
    err?.message ?? `Request failed (${status}).`,
    err?.correlation_id,
  );
}

/**
 * A 401 anywhere (except the auth probe itself) means the session is gone.
 * The auth context listens for this event and clears identity + protected
 * state; each view does not have to detect it individually.
 */
export const UNAUTHORIZED_EVENT = "prairieops:unauthorized";

function notifyUnauthorized(path: string, status: number): void {
  if (status === 401 && path !== "/api/v1/auth/me" && typeof window !== "undefined") {
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
}

async function parse(res: Response): Promise<unknown> {
  return res.json().catch(() => null);
}

export async function apiGet<T>(path: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { headers: { Accept: "application/json" } });
  } catch {
    throw new ApiError(0, "network_error", "Could not reach the API.");
  }
  const body = await parse(res);
  if (!res.ok) {
    notifyUnauthorized(path, res.status);
    throw toError(res.status, body);
  }
  return body as T;
}

export async function apiSend<T>(
  path: string,
  method: "POST" | "PATCH" | "DELETE",
  payload?: unknown,
  idempotencyKey?: string,
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": "application/json",
  };
  const csrf = readCookie("prairieops_csrf");
  if (csrf) headers["X-CSRF-Token"] = csrf;
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;

  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers,
      body: payload === undefined ? undefined : JSON.stringify(payload),
    });
  } catch {
    throw new ApiError(0, "network_error", "Could not reach the API.");
  }
  const body = await parse(res);
  if (!res.ok) {
    notifyUnauthorized(path, res.status);
    throw toError(res.status, body);
  }
  return body as T;
}
