/**
 * In-memory mock of the API contract (docs/api/openapi.yaml), used by unit tests and by
 * `VITE_USE_MOCKS=true npm run dev` until the backend endpoints are implemented.
 * Demo account: demo@example.com / password123
 *
 * Behaviour mirrors the spec where the UI depends on it:
 * - every resource belongs to one user; other users get 404 (FR-07),
 * - documents move queued → processing → ready on successive polls (FR-02);
 *   a filename containing "fail" ends in `failed`,
 * - uploads are checked for type (415) and size (413), and re-uploading the same file into a
 *   collection returns the existing document (NFR-04).
 */
import { http, HttpResponse } from "msw";

import type { Credentials, User } from "../api/auth";
import { API_URL, type Page } from "../api/client";
import type { Collection, DocumentItem } from "../api/collections";
import { ALLOWED_EXTENSIONS, MAX_UPLOAD_MB } from "../lib/files";

export const DEMO_USER: Credentials = { email: "demo@example.com", password: "password123" };

interface MockUser extends User {
  password: string;
}

interface MockCollection extends Omit<Collection, "document_count"> {
  ownerId: string;
}

interface MockDocument extends DocumentItem {
  ownerId: string;
  sha256?: string;
  /** Number of status polls seen; drives the queued → processing → ready lifecycle. */
  polls: number;
}

interface MockDb {
  nextId: number;
  users: Map<string, MockUser>;
  collections: MockCollection[];
  documents: MockDocument[];
}

let db: MockDb;

function makeId(): string {
  return `00000000-0000-4000-8000-${String(db.nextId++).padStart(12, "0")}`;
}

const now = () => new Date().toISOString();

/** Restore the initial state: only the demo user, no data (called between tests). */
export function resetMockDb(): void {
  db = { nextId: 1, users: new Map(), collections: [], documents: [] };
  db.users.set(DEMO_USER.email, { id: makeId(), ...DEMO_USER });
}
resetMockDb();

/** Sample data for manual testing in the browser (not used by unit tests). */
export function seedDemoData(): void {
  const owner = db.users.get(DEMO_USER.email)!;
  const collection: MockCollection = {
    id: makeId(),
    ownerId: owner.id,
    name: "NIST SP 800 series",
    description: "Public NIST security and privacy guidance",
    created_at: now(),
  };
  db.collections.push(collection);
  for (const [filename, size] of [
    ["NIST.SP.800-53r5.pdf", 5_912_331],
    ["NIST.SP.800-61r2.pdf", 1_482_133],
    ["access-control-overview.pdf", 18_204],
  ] as const) {
    db.documents.push({
      id: makeId(),
      ownerId: owner.id,
      collection_id: collection.id,
      filename,
      size_bytes: size,
      status: "ready",
      error: null,
      created_at: now(),
      polls: 2,
    });
  }
}

/** Token of an existing mock user, for tests that start signed in. */
export function mockTokenFor(email: string): string {
  const user = db.users.get(email);
  if (!user) throw new Error(`No mock user ${email}`);
  return `${TOKEN_PREFIX}${user.id}`;
}

/* ---------------- helpers ---------------- */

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
  const prefix = `Bearer ${TOKEN_PREFIX}`;
  const id = header.startsWith(prefix) ? header.slice(prefix.length) : null;
  return [...db.users.values()].find((u) => u.id === id);
}

function paginate<T>(items: T[], request: Request): Page<T> {
  const params = new URL(request.url).searchParams;
  const limit = Math.min(Number(params.get("limit") ?? 20), 100);
  const offset = Number(params.get("offset") ?? 0);
  return { items: items.slice(offset, offset + limit), total: items.length, limit, offset };
}

function toCollection(c: MockCollection): Collection {
  return {
    id: c.id,
    name: c.name,
    description: c.description,
    created_at: c.created_at,
    document_count: db.documents.filter((d) => d.collection_id === c.id).length,
  };
}

function toDocument(d: MockDocument): DocumentItem {
  return {
    id: d.id,
    collection_id: d.collection_id,
    filename: d.filename,
    size_bytes: d.size_bytes,
    status: d.status,
    error: d.error,
    created_at: d.created_at,
  };
}

/** Advance a document one step through its lifecycle each time its status is read. */
function advance(d: MockDocument): void {
  if (d.status === "ready" || d.status === "failed") return;
  d.polls += 1;
  if (d.polls === 1) d.status = "processing";
  else if (d.filename.toLowerCase().includes("fail")) {
    d.status = "failed";
    // Same shape as the ingestion worker's error: "<ExceptionClass>: <message>".
    d.error = "ValueError: No extractable text found in the document.";
  } else d.status = "ready";
}

function ownCollection(user: MockUser, id: string | readonly string[] | undefined) {
  return db.collections.find((c) => c.id === id && c.ownerId === user.id);
}

/* ---------------- handlers ---------------- */

export const handlers = [
  // ----- auth (FR-01)
  http.post(url("/v1/auth/register"), async ({ request }) => {
    const body = (await request.json()) as Partial<Credentials>;
    const email = body.email?.trim().toLowerCase();
    if (!email || !body.password || body.password.length < 8) {
      return apiError(422, "validation_error", "Password must be at least 8 characters.");
    }
    if (db.users.has(email)) {
      return apiError(409, "conflict", "An account with this email already exists.");
    }
    const user: MockUser = { id: makeId(), email, password: body.password };
    db.users.set(email, user);
    return HttpResponse.json({ id: user.id, email: user.email }, { status: 201 });
  }),

  http.post(url("/v1/auth/login"), async ({ request }) => {
    const body = (await request.json()) as Partial<Credentials>;
    const user = db.users.get(body.email?.trim().toLowerCase() ?? "");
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

  // ----- collections (FR-06, FR-07)
  http.get(url("/v1/collections"), ({ request }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    const mine = db.collections
      .filter((c) => c.ownerId === user.id)
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .map(toCollection);
    return HttpResponse.json(paginate(mine, request));
  }),

  http.post(url("/v1/collections"), async ({ request }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    const body = (await request.json()) as { name?: string; description?: string | null };
    const name = body.name?.trim();
    if (!name) return apiError(422, "validation_error", "Name is required.");
    const collection: MockCollection = {
      id: makeId(),
      ownerId: user.id,
      name,
      description: body.description ?? null,
      created_at: now(),
    };
    db.collections.push(collection);
    return HttpResponse.json(toCollection(collection), { status: 201 });
  }),

  // ----- documents (FR-02)
  http.get(url("/v1/collections/:collectionId/documents"), ({ request, params }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    if (!ownCollection(user, params.collectionId)) {
      return apiError(404, "not_found", "Collection not found");
    }
    const docs = db.documents
      .filter((d) => d.collection_id === params.collectionId)
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
    docs.forEach(advance);
    return HttpResponse.json(paginate(docs.map(toDocument), request));
  }),

  http.post(url("/v1/collections/:collectionId/documents"), async ({ request, params }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    const collection = ownCollection(user, params.collectionId);
    if (!collection) return apiError(404, "not_found", "Collection not found");

    // Not `instanceof File`: in tests the parsed part comes from Node's fetch, another File class.
    const part = (await request.formData()).get("file");
    if (part === null || typeof part === "string") {
      return apiError(422, "validation_error", "A file is required.");
    }
    const file = part as File;
    const lower = file.name.toLowerCase();
    if (!ALLOWED_EXTENSIONS.some((ext) => lower.endsWith(ext))) {
      return apiError(415, "unsupported_media_type", "Only PDF files are supported.");
    }
    if (file.type !== "application/pdf" && file.type !== "application/x-pdf") {
      return apiError(415, "unsupported_media_type", "Only PDF files are supported.");
    }
    if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
      return apiError(413, "payload_too_large", `Files must be ${MAX_UPLOAD_MB} MB or smaller.`);
    }

    const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
    const sha256 = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
    const existing = db.documents.find(
      (d) => d.collection_id === collection.id && d.sha256 === sha256,
    );
    if (existing) return HttpResponse.json(toDocument(existing), { status: 202 });

    const doc: MockDocument = {
      id: makeId(),
      ownerId: user.id,
      collection_id: collection.id,
      sha256,
      filename: file.name,
      size_bytes: file.size,
      status: "queued",
      error: null,
      created_at: now(),
      polls: 0,
    };
    db.documents.push(doc);
    return HttpResponse.json(toDocument(doc), { status: 202 });
  }),
];
