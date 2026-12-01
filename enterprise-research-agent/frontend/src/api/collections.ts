import { api, type Page } from "./client";

export interface Collection {
  id: string;
  name: string;
  description: string | null;
  document_count: number;
  created_at: string;
}

export interface CollectionCreate {
  name: string;
  description?: string | null;
}

export type DocumentStatus = "queued" | "processing" | "ready" | "failed";

export interface DocumentItem {
  id: string;
  collection_id: string;
  filename: string;
  size_bytes: number;
  status: DocumentStatus;
  error?: string | null;
  created_at: string;
}

/** Largest page the API allows (see `page_params` in backend/app/api/deps.py). */
const MAX_PAGE = 100;

export const collectionsApi = {
  list: (offset = 0) =>
    api<Page<Collection>>(`/v1/collections?limit=${MAX_PAGE}&offset=${offset}`),
  create: (body: CollectionCreate) =>
    api<Collection>("/v1/collections", { method: "POST", body: JSON.stringify(body) }),
  listDocuments: (collectionId: string, offset = 0) =>
    api<Page<DocumentItem>>(
      `/v1/collections/${collectionId}/documents?limit=${MAX_PAGE}&offset=${offset}`,
    ),
  upload: (collectionId: string, file: File) => {
    const form = new FormData();
    // Windows may report a PDF as an unknown type. The API also validates its contents.
    const pdf = file.name.toLowerCase().endsWith(".pdf") &&
      file.type !== "application/pdf" && file.type !== "application/x-pdf"
      ? new File([file], file.name, { type: "application/pdf", lastModified: file.lastModified })
      : file;
    form.append("file", pdf);
    return api<DocumentItem>(`/v1/collections/${collectionId}/documents`, {
      method: "POST",
      body: form,
    });
  },
};

/** Load every page for collection navigation and research selection, keeping IDs unique. */
export async function listAllCollections(): Promise<Collection[]> {
  const first = await collectionsApi.list();
  const items = [...first.items];
  for (let offset = first.limit; offset < first.total;) {
    const next = await collectionsApi.list(offset);
    items.push(...next.items);
    if (!next.items.length) break;
    offset += next.limit;
  }
  return [...new Map(items.map((collection) => [collection.id, collection])).values()];
}
