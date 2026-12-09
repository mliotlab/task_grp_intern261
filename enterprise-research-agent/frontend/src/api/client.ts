/**
 * Thin typed wrapper around fetch. Types mirror docs/api/openapi.yaml.
 * TODO(Sprint 3): generate types from the OpenAPI spec (e.g. `openapi-typescript`) instead of
 * maintaining them by hand.
 */
export const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

const TOKEN_KEY = "era.token";

/** Fired on `window` when an authenticated request comes back 401 (expired or revoked token). */
export const UNAUTHORIZED_EVENT = "era:unauthorized";

export const auth = {
  get token(): string | null {
    try {
      return localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  set token(value: string | null) {
    try {
      if (value) localStorage.setItem(TOKEN_KEY, value);
      else localStorage.removeItem(TOKEN_KEY);
    } catch {
      // Storage unavailable (private mode, blocked cookies): the session lasts for this tab only.
    }
  },
};

/** Body of every non-2xx response: `{"error": {...}}` (Requirement 9.5). */
export interface ErrorBody {
  code: string;
  message: string;
  request_id?: string;
  details?: Record<string, unknown>[] | null;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  readonly details?: Record<string, unknown>[] | null;

  constructor(status: number, body: ErrorBody) {
    super(body.message);
    this.name = "ApiError";
    this.status = status;
    this.code = body.code;
    this.requestId = body.request_id;
    this.details = body.details;
  }
}

async function toApiError(res: Response): Promise<ApiError> {
  const body: unknown = await res.json().catch(() => null);
  const error = (body as { error?: Partial<ErrorBody> } | null)?.error;
  if (error && typeof error.message === "string") {
    return new ApiError(res.status, {
      code: error.code ?? "error",
      message: error.message,
      request_id: error.request_id,
      details: error.details,
    });
  }
  return new ApiError(res.status, {
    code: "http_error",
    message: res.statusText || `Request failed (${res.status})`,
    request_id: res.headers.get("X-Request-ID") ?? undefined,
  });
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = auth.token;
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");

  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, {
      code: "network_error",
      message: "Can't reach the server. Check your connection and try again.",
    });
  }

  if (!res.ok) {
    if (res.status === 401 && token) {
      auth.token = null;
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    throw await toApiError(res);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

/** Envelope of every list endpoint (offset pagination). */
export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";

export interface ResearchStep {
  name: string;
  status: string;
  duration_ms?: number | null;
}

export interface Citation {
  marker: string;
  document_id: string;
  chunk_id: string;
  filename: string;
  page?: number | null;
  section?: string | null;
}

export interface ResearchJob {
  job_id: string;
  question: string;
  status: JobStatus;
  steps: ResearchStep[];
  report_markdown?: string | null;
  citations: Citation[];
  error?: string | null;
  created_at: string;
  updated_at: string;
  /** Optional for older responses; ERA-81 exposes authoritative timing fields. */
  started_at?: string | null;
  finished_at?: string | null;
  processing_ms?: number;
}
