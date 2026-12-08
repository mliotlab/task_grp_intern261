import { api, type JobStatus, type Page, type ResearchJob } from "./client";

export interface ResearchCreate {
  question: string;
  collection_id: string;
  web_search?: boolean;
}

export interface ResearchAccepted {
  job_id: string;
  status: JobStatus;
}

/** Source passage behind a citation (GET /v1/chunks/{id}). */
export interface Chunk {
  id: string;
  document_id: string;
  filename: string;
  page: number | null;
  section: string | null;
  text: string;
}

/** Limits from ResearchCreate in backend/app/schemas/research.py. */
export const QUESTION_MIN = 10;
export const QUESTION_MAX = 2000;

export const researchApi = {
  list: (q = "", limit = 20, offset = 0) => {
    const params = new URLSearchParams({ q, limit: String(limit), offset: String(offset) });
    return api<Page<ResearchJob>>(`/v1/research?${params}`);
  },
  create: (body: ResearchCreate) =>
    api<ResearchAccepted>("/v1/research", { method: "POST", body: JSON.stringify(body) }),
  get: (jobId: string) => api<ResearchJob>(`/v1/research/${jobId}`),
  getChunk: (chunkId: string) => api<Chunk>(`/v1/chunks/${chunkId}`),
};
