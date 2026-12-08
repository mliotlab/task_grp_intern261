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
import { API_URL, type Page, type ResearchJob } from "../api/client";
import type { Collection, DocumentItem } from "../api/collections";
import type { Chunk } from "../api/research";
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

interface MockJob extends ResearchJob {
  ownerId: string;
  collectionId: string;
  attempts: number;
  /** Polls to stay queued with the previous error, so the retry state is visible in dev. */
  retryWait: number;
}

interface MockChunk extends Chunk {
  ownerId: string;
}

interface MockDb {
  nextId: number;
  users: Map<string, MockUser>;
  collections: MockCollection[];
  documents: MockDocument[];
  jobs: MockJob[];
  chunks: MockChunk[];
}

let db: MockDb;

function makeId(): string {
  return `00000000-0000-4000-8000-${String(db.nextId++).padStart(12, "0")}`;
}

const now = () => new Date().toISOString();

/** Restore the initial state: only the demo user, no data (called between tests). */
export function resetMockDb(): void {
  db = { nextId: 1, users: new Map(), collections: [], documents: [], jobs: [], chunks: [] };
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

  // ----- research jobs (FR-03, FR-04, FR-05, FR-08)
  http.get(url("/v1/research"), ({ request }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    const q = (new URL(request.url).searchParams.get("q") ?? "").trim().toLowerCase();
    // Literal substring only; SQL wildcard escaping is verified by backend integration tests.
    const jobs = db.jobs.filter((job) => job.ownerId === user.id && job.question.toLowerCase().includes(q))
      .sort((a, b) => b.created_at.localeCompare(a.created_at) || b.job_id.localeCompare(a.job_id));
    return HttpResponse.json(paginate(jobs.map(toJob), request));
  }),
  http.post(url("/v1/research"), async ({ request }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    const body = (await request.json()) as { question?: string; collection_id?: string };
    const question = body.question?.trim() ?? "";
    if (question.length < 10) {
      return apiError(422, "validation_error", "The question must be at least 10 characters.");
    }
    const collection = ownCollection(user, body.collection_id);
    if (!collection) return apiError(404, "not_found", "Collection not found");

    const job: MockJob = {
      job_id: makeId(),
      ownerId: user.id,
      collectionId: collection.id,
      question,
      status: "queued",
      steps: [],
      report_markdown: null,
      citations: [],
      error: null,
      attempts: 0,
      retryWait: 0,
      created_at: now(),
      updated_at: now(),
    };
    db.jobs.push(job);
    return HttpResponse.json({ job_id: job.job_id, status: job.status }, { status: 202 });
  }),

  http.post(url("/v1/research/:jobId/cancel"), ({ request, params }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    const job = db.jobs.find((j) => j.job_id === params.jobId && j.ownerId === user.id);
    if (!job) return apiError(404, "not_found", "Research job not found");
    if (job.status !== "queued" && job.status !== "running") return apiError(409, "conflict", "Job has already finished");
    job.status = "cancelled";
    job.error = null;
    job.finished_at = now();
    job.updated_at = now();
    return HttpResponse.json(toJob(job));
  }),

  http.post(url("/v1/research/:jobId/retry"), ({ request, params }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    const job = db.jobs.find((j) => j.job_id === params.jobId && j.ownerId === user.id);
    if (!job) return apiError(404, "not_found", "Research job not found");
    if (job.status !== "failed") return apiError(409, "conflict", "Only failed jobs can be retried");
    Object.assign(job, { status: "queued", attempts: 0, retryWait: 0, steps: [], citations: [], report_markdown: null, error: null, finished_at: null, updated_at: now() });
    return HttpResponse.json({ job_id: job.job_id, status: job.status }, { status: 202 });
  }),

  http.get(url("/v1/research/:jobId"), ({ request, params }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    const job = db.jobs.find((j) => j.job_id === params.jobId && j.ownerId === user.id);
    if (!job) return apiError(404, "not_found", "Research job not found");
    advanceJob(job);
    return HttpResponse.json(toJob(job));
  }),

  http.get(url("/v1/documents/:documentId"), ({ request, params }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    const document = db.documents.find((d) => d.id === params.documentId && d.ownerId === user.id);
    return document ? HttpResponse.json(toDocument(document)) : apiError(404, "not_found", "Document not found");
  }),

  http.get(url("/v1/chunks/:chunkId"), ({ request, params }) => {
    const user = currentUser(request);
    if (!user) return apiError(401, "unauthorized", "Not authenticated");
    const chunk = db.chunks.find((c) => c.id === params.chunkId && c.ownerId === user.id);
    if (!chunk) return apiError(404, "not_found", "Chunk not found");
    const out: Chunk = {
      id: chunk.id,
      document_id: chunk.document_id,
      filename: chunk.filename,
      page: chunk.page,
      section: chunk.section,
      text: chunk.text,
    };
    return HttpResponse.json(out);
  }),
];

/* ---------------- research job simulation ---------------- */

// Match the full pipeline on main; these mock timings are not benchmark evidence.
const STEP_NAMES = ["plan", "retrieve", "extract", "write", "verify_citations"];

const PASSAGES = [
  {
    section: "AC-2 Account Management",
    text: "The organization defines and documents the types of accounts allowed and specifically prohibited for use within the system, assigns account managers, and requires approvals for requests to create accounts.",
  },
  {
    section: "AC-6 Least Privilege",
    text: "Employ the principle of least privilege, allowing only authorized accesses for users (or processes acting on behalf of users) that are necessary to accomplish assigned organizational tasks.",
  },
  {
    section: "AC-6(7) Review of User Privileges",
    text: "Review the privileges assigned to defined roles or classes of users at an organization-defined frequency to validate the need for such privileges, and reassign or remove privileges, if necessary.",
  },
];

function buildReport(job: MockJob): void {
  const docs = db.documents.filter((d) => d.collection_id === job.collectionId && d.status === "ready");
  job.citations = PASSAGES.map((passage, i) => {
    const doc = docs[i % docs.length];
    const chunkId = makeId();
    const page = 12 + i * 9;
    db.chunks.push({
      id: chunkId,
      ownerId: job.ownerId,
      document_id: doc.id,
      filename: doc.filename,
      page,
      section: passage.section,
      text: passage.text,
    });
    return {
      marker: `[${i + 1}]`,
      document_id: doc.id,
      chunk_id: chunkId,
      filename: doc.filename,
      page,
      section: passage.section,
    };
  });
  job.report_markdown = [
    "## Summary",
    `Across ${docs.length === 1 ? "the uploaded document" : `${docs.length} documents`}, the guidance is consistent: accounts are created deliberately, given only the access their task needs, and reviewed on a schedule [1][2].`,
    "",
    "## Findings",
    "- **Defined account types.** The organisation documents which account types are allowed and assigns an account manager to approve new accounts [1].",
    "- **Least privilege.** Users and processes receive only the access needed for their assigned tasks [2].",
    "- **Periodic review.** Privileges for each role are reviewed at a defined frequency and removed when no longer needed [3].",
    "",
    "## Conclusion",
    "Treat account management as a lifecycle: approve, restrict, then review. Start with privileged accounts, where the risk is highest [2][3].",
  ].join("\n");
}

/** One pipeline step completes each time the job is polled. */
function advanceJob(job: MockJob): void {
  if (job.status !== "queued" && job.status !== "running") return;
  job.updated_at = now();
  if (job.status === "queued") {
    if (job.retryWait > 0) {
      job.retryWait -= 1;
      return;
    }
    // Claiming an attempt resets progress, error and results (ERA-44 Part B).
    job.status = "running";
    job.started_at ??= now();
    job.attempts += 1;
    job.steps = [];
    job.error = null;
    return;
  }
  const next = STEP_NAMES[job.steps.length];
  const readyDocs = db.documents.filter(
    (d) => d.collection_id === job.collectionId && d.status === "ready",
  );
  if (next === "retrieve" && (readyDocs.length === 0 || job.question.toLowerCase().includes("fail"))) {
    job.steps.push({ name: next, status: "failed", duration_ms: 120 });
    job.status = "failed";
    job.finished_at = now();
    job.error =
      readyDocs.length === 0
        ? "No ready documents in this collection. Wait for processing to finish and try again."
        : "Retrieval failed: the vector index did not respond.";
    return;
  }
  if (next === "write" && job.attempts === 1 && job.question.toLowerCase().includes("retry")) {
    // A transient failure with retries left: back to queued, keeping the error and the steps.
    job.steps.push({ name: next, status: "failed", duration_ms: 200 });
    job.status = "queued";
    job.error = "The language model did not respond in time.";
    job.retryWait = 2;
    return;
  }
  job.steps.push({ name: next, status: "done", duration_ms: 300 + job.steps.length * 450 });
  if (job.steps.length === STEP_NAMES.length) {
    buildReport(job);
    job.status = "succeeded";
    job.finished_at = now();
  }
}

function toJob(job: MockJob): ResearchJob {
  return {
    job_id: job.job_id,
    question: job.question,
    status: job.status,
    steps: job.steps.map((s) => ({ ...s })),
    report_markdown: job.report_markdown,
    citations: job.citations,
    error: job.error,
    created_at: job.created_at,
    updated_at: job.updated_at,
    started_at: job.started_at ?? null,
    finished_at: job.finished_at ?? null,
    processing_ms: job.processing_ms ?? 0,
  };
}
