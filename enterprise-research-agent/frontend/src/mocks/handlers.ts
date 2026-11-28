/**
 * In-memory mock of the API contract (docs/api/openapi.yaml), used by unit tests and by
 * `VITE_USE_MOCKS=true npm run dev` until the backend endpoints are implemented.
 * Demo account: demo@example.com / password123
 */
import { http, HttpResponse } from "msw";

import type { Credentials, User } from "../api/auth";
import { API_URL } from "../api/client";

export const DEMO_USER: Credentials = { email: "demo@example.com", password: "password123" };

interface MockUser extends User {
  password: string;
}

let nextId = 1;
let users = new Map<string, MockUser>();

function makeId(): string {
  return `00000000-0000-4000-8000-${String(nextId++).padStart(12, "0")}`;
}

/** Restore the initial state (called between tests). */
export function resetMockDb(): void {
  nextId = 1;
  users = new Map([[DEMO_USER.email, { id: makeId(), ...DEMO_USER }]]);
}
resetMockDb();

const url = (path: string) => `${API_URL}${path}`;

function apiError(status: number, code: string, message: string) {
  const requestId = `mock${Date.now().toString(16)}`;
  return HttpResponse.json(
    { error: { code, message, request_id: requestId } },
    { status, headers: { "X-Request-ID": requestId } },
  );
}

const TOKEN_PREFIX = "mock-token.";

function currentUser(request: Request): MockUser | undefined {
  const header = request.headers.get("Authorization") ?? "";
  const id = header.startsWith(`Bearer ${TOKEN_PREFIX}`)
    ? header.slice(`Bearer ${TOKEN_PREFIX}`.length)
    : null;
  return [...users.values()].find((u) => u.id === id);
}

export const handlers = [
  http.post(url("/v1/auth/register"), async ({ request }) => {
    const body = (await request.json()) as Partial<Credentials>;
    const email = body.email?.trim().toLowerCase();
    if (!email || !body.password || body.password.length < 8) {
      return apiError(422, "validation_error", "Password must be at least 8 characters.");
    }
    if (users.has(email)) {
      return apiError(409, "conflict", "An account with this email already exists.");
    }
    const user: MockUser = { id: makeId(), email, password: body.password };
    users.set(email, user);
    return HttpResponse.json({ id: user.id, email: user.email }, { status: 201 });
  }),

  http.post(url("/v1/auth/login"), async ({ request }) => {
    const body = (await request.json()) as Partial<Credentials>;
    const user = users.get(body.email?.trim().toLowerCase() ?? "");
    if (!user || user.password !== body.password) {
      return apiError(401, "unauthorized", "Invalid email or password.");
    }
    return HttpResponse.json({
      access_token: `${TOKEN_PREFIX}${user.id}`,
      token_type: "bearer",
      expires_in: 3600,
    });
  }),

  http.get(url("/v1/auth/me"), ({ request }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    return HttpResponse.json({ id: user.id, email: user.email });
  }),
];
