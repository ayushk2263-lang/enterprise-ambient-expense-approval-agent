import { env } from "@/lib/env";

/**
 * Typed API client.
 *
 * Responsibilities are deliberately narrow: build the URL, send credentials,
 * translate the backend error envelope into a typed exception. Business logic
 * and caching live in hooks, not here.
 *
 * Error shape (docs/API.md §1.6):
 *   { "error": { "code", "message", "details" }, "request_id" }
 */

export interface ApiErrorDetail {
  field?: string;
  issue?: string;
}

interface ApiErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    details?: ApiErrorDetail[];
  };
  request_id?: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: ApiErrorDetail[];
  readonly requestId: string | undefined;

  constructor(
    status: number,
    code: string,
    message: string,
    details: ApiErrorDetail[] = [],
    requestId?: string,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }
}

async function toApiError(response: Response): Promise<ApiError> {
  let envelope: ApiErrorEnvelope | undefined;
  try {
    envelope = (await response.json()) as ApiErrorEnvelope;
  } catch {
    envelope = undefined;
  }
  return new ApiError(
    response.status,
    envelope?.error?.code ?? `HTTP_${response.status}`,
    envelope?.error?.message ?? response.statusText ?? "Request failed",
    envelope?.error?.details ?? [],
    envelope?.request_id,
  );
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  /** JSON-serialised unless already a FormData instance. */
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

/** Endpoints that must not attempt a token refresh (they are the refresh path). */
const NO_REFRESH_PATHS = ["/auth/login", "/auth/refresh"];

let refreshInFlight: Promise<boolean> | null = null;

/**
 * Exchange the refresh cookie for a new access cookie.
 *
 * Access tokens are deliberately short-lived (15 minutes). Without a refresh
 * the client became anonymous the moment one expired and bounced to the login
 * screen even though a valid refresh cookie was still present. Concurrent 401s
 * share a single refresh request.
 */
function refreshSession(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = fetch(`${env.apiBaseUrl}/auth/refresh`, {
      method: "POST",
      credentials: "include",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: "{}",
    })
      .then((response) => response.ok)
      .catch(() => false)
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

/** Read a cookie by name (only the non-HttpOnly CSRF cookie is readable). */
export function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie
    .split("; ")
    .find((entry) => entry.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const url = `${env.apiBaseUrl}${path.startsWith("/") ? path : `/${path}`}`;
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json", ...options.headers };

  // Double-submit CSRF token for cookie-authenticated mutations.
  if (!SAFE_METHODS.has(method)) {
    const csrf = readCookie("expensiq_csrf");
    if (csrf) headers["X-CSRF-Token"] = csrf;
  }

  let body: BodyInit | undefined;
  if (options.body !== undefined) {
    if (options.body instanceof FormData) {
      body = options.body;
    } else {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.body);
    }
  }

  const send = () =>
    fetch(url, {
      method,
      headers,
      body,
      // Session cookies (HttpOnly) are used from Phase 4 onwards.
      credentials: "include",
      signal: options.signal,
    });

  let response = await send();

  // An expired access token is recoverable: refresh once, then replay the call.
  // The API rejects an unauthenticated request before doing any work, so a
  // replay cannot duplicate a mutation.
  const refreshable = !NO_REFRESH_PATHS.some((prefix) => path.startsWith(prefix));
  if (response.status === 401 && refreshable && (await refreshSession())) {
    response = await send();
  }

  if (!response.ok) {
    throw await toApiError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string, options?: Omit<RequestOptions, "method" | "body">) =>
    apiRequest<T>(path, { ...options, method: "GET" }),
  post: <T>(path: string, body?: unknown, options?: Omit<RequestOptions, "method" | "body">) =>
    apiRequest<T>(path, { ...options, method: "POST", body }),
  patch: <T>(path: string, body?: unknown, options?: Omit<RequestOptions, "method" | "body">) =>
    apiRequest<T>(path, { ...options, method: "PATCH", body }),
  delete: <T>(path: string, options?: Omit<RequestOptions, "method" | "body">) =>
    apiRequest<T>(path, { ...options, method: "DELETE" }),
} as const;

export interface HealthResponse {
  status: string;
  version: string;
  time: string;
}

export const healthApi = {
  /** Liveness probe — see docs/API.md §12.1. */
  check: () => api.get<HealthResponse>("/health"),
} as const;
