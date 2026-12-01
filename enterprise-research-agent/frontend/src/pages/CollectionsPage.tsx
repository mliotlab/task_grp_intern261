import { type FormEvent, useCallback, useEffect, useState } from "react";
import { Navigate, NavLink, useNavigate, useParams } from "react-router-dom";

import { ApiError } from "../api/client";
import {
  type Collection,
  collectionsApi,
  type DocumentItem,
  type DocumentStatus,
} from "../api/collections";
import { EmptyState } from "../components/EmptyState";
import { AlertCircleIcon, FileTextIcon, FolderIcon, PlusIcon } from "../components/icons";
import { StatusBadge, type StatusTone } from "../components/StatusBadge";
import { UploadDropzone } from "../components/UploadDropzone";
import { usePolling } from "../hooks/usePolling";
import { errorMessage, userFacingError } from "../lib/errors";
import { validateUpload } from "../lib/files";
import { formatBytes, formatDateTime, pluralize } from "../lib/format";

const DOCUMENT_STATUS: Record<DocumentStatus, { tone: StatusTone; label: string }> = {
  queued: { tone: "neutral", label: "Queued" },
  processing: { tone: "progress", label: "Processing" },
  ready: { tone: "success", label: "Ready" },
  failed: { tone: "danger", label: "Failed" },
};

const isPending = (d: DocumentItem) => d.status === "queued" || d.status === "processing";

function upsert(list: DocumentItem[] | null, doc: DocumentItem): DocumentItem[] {
  const items = list ?? [];
  return items.some((d) => d.id === doc.id)
    ? items.map((d) => (d.id === doc.id ? doc : d))
    : [doc, ...items];
}

/* ---------------- Create collection ---------------- */

function CreateCollectionForm({
  onCreated,
  onCancel,
}: {
  onCreated: (collection: Collection) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const created = await collectionsApi.create({
        name: name.trim(),
        description: description.trim() || null,
      });
      onCreated(created);
    } catch (err) {
      setError(errorMessage(err, "Could not create the collection."));
      setSaving(false);
    }
  }

  return (
    <form className="create-collection" onSubmit={onSubmit}>
      <div className="field">
        <label htmlFor="collection-name">Name</label>
        <input
          id="collection-name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="e.g. Security policies"
          maxLength={200}
          required
          autoFocus
        />
      </div>
      <div className="field">
        <label htmlFor="collection-description">
          Description <span className="label-optional">optional</span>
        </label>
        <input
          id="collection-description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          maxLength={1000}
        />
      </div>
      {error && (
        <div role="alert" className="form-error">
          <AlertCircleIcon />
          <span>{error}</span>
        </div>
      )}
      <div className="form-actions">
        <button type="button" className="button button-ghost button-sm" onClick={onCancel}>
          Cancel
        </button>
        <button
          type="submit"
          className="button button-primary button-sm"
          disabled={saving || !name.trim()}
        >
          {saving ? "Creating…" : "Create collection"}
        </button>
      </div>
    </form>
  );
}

/* ---------------- Documents of one collection ---------------- */

function CollectionDetail({
  collection,
  onDocumentsChanged,
}: {
  collection: Collection;
  onDocumentsChanged: () => void;
}) {
  const [documents, setDocuments] = useState<DocumentItem[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [uploadErrors, setUploadErrors] = useState<string[]>([]);
  const [uploadNotices, setUploadNotices] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);
  const [notFound, setNotFound] = useState(false);
  const [documentPages, setDocumentPages] = useState(1);
  const [documentTotal, setDocumentTotal] = useState(0);
  const [loadingDocuments, setLoadingDocuments] = useState(false);

  const loadDocuments = useCallback(async () => {
    setLoadingDocuments(true);
    try {
      const first = await collectionsApi.listDocuments(collection.id);
      const items = [...first.items];
      let offset = first.limit;
      // Refresh every visible page so polling never discards documents loaded with Load more.
      for (let pageNumber = 1; pageNumber < documentPages && offset < first.total; pageNumber++) {
        const next = await collectionsApi.listDocuments(collection.id, offset);
        items.push(...next.items);
        if (!next.items.length) break;
        offset += next.limit;
      }
      setDocuments([...new Map(items.map((doc) => [doc.id, doc])).values()]);
      setDocumentTotal(first.total);
      setLoadError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setNotFound(true);
        setDocuments(null);
      } else {
        setLoadError(errorMessage(err, "Could not load the documents."));
      }
    } finally {
      setLoadingDocuments(false);
    }
  }, [collection.id, documentPages]);

  useEffect(() => {
    void loadDocuments();
  }, [loadDocuments]);

  // FR-02: refresh while any document is still queued or processing.
  usePolling(
    loadDocuments,
    !notFound && !loadingDocuments && !uploading && (documents?.some(isPending) ?? false),
  );

  async function onFiles(files: File[]) {
    const problems: string[] = [];
    const valid = files.filter((file) => {
      const problem = validateUpload(file);
      if (problem) problems.push(problem);
      return !problem;
    });
    setUploadErrors(problems);
    setUploadNotices([]);
    if (!valid.length) return;

    setUploading(true);
    const knownIds = new Set(documents?.map((doc) => doc.id));
    const notices: string[] = [];
    for (const file of valid) {
      try {
        const doc = await collectionsApi.upload(collection.id, file);
        if (knownIds.has(doc.id) || doc.status === "failed" || doc.status === "ready") {
          notices.push(`${file.name}: already in this collection (status: ${doc.status}).${
            doc.status === "failed" ? " Uploading it again does not retry processing." : ""
          }`);
        }
        knownIds.add(doc.id);
        setDocuments((prev) => upsert(prev, doc));
      } catch (err) {
        problems.push(`${file.name}: ${errorMessage(err, "upload failed.")}`);
      }
    }
    setUploadErrors([...problems]);
    setUploadNotices(notices);
    await loadDocuments();
    setUploading(false);
    onDocumentsChanged();
  }

  const readyCount = documents?.filter((d) => d.status === "ready").length ?? 0;

  if (notFound) {
    return (
      <section className="card">
        <EmptyState
          icon={<FolderIcon size={24} />}
          title="Collection not found"
          description="It may have been deleted, or it belongs to another account."
        />
      </section>
    );
  }

  return (
    <section className="card collection-detail" aria-labelledby="collection-title">
      <header className="collection-detail-header">
        <div>
          <h2 id="collection-title">{collection.name}</h2>
          {collection.description && <p className="muted">{collection.description}</p>}
        </div>
        {documents && documents.length > 0 && (
          <p className="collection-meta">
            {pluralize(documentTotal, "document")} · {readyCount} ready in this view
          </p>
        )}
      </header>

      <UploadDropzone onFiles={onFiles} busy={uploading} />

      {uploadNotices.length > 0 && (
        <div role="status" className="upload-notice">
          <AlertCircleIcon />
          <ul className="error-list">
            {uploadNotices.map((message, index) => (
              <li key={index}>{message}</li>
            ))}
          </ul>
        </div>
      )}

      {uploadErrors.length > 0 && (
        <div role="alert" className="form-error">
          <AlertCircleIcon />
          <ul className="error-list">
            {uploadErrors.map((msg) => (
              <li key={msg}>{msg}</li>
            ))}
          </ul>
        </div>
      )}

      {loadError && (
        <div role="alert" className="form-error">
          <AlertCircleIcon />
          <span>{loadError}</span>
          <button
            type="button"
            className="link-button"
            disabled={loadingDocuments}
            onClick={() => void loadDocuments()}
          >
            Retry
          </button>
        </div>
      )}

      {documents === null && !loadError && <div className="skeleton skeleton-table" />}

      {documents && documents.length === 0 && (
        <p className="muted documents-empty">No documents yet. Upload a few files to start.</p>
      )}

      {documents && documents.length > 0 && (
        <div className="table-wrap">
          <table className="documents-table">
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col" className="col-size">
                  Size
                </th>
                <th scope="col" className="col-date">
                  Added
                </th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {documents.map((doc) => {
                const retrying = doc.status === "queued" && Boolean(doc.error);
                const status = retrying
                  ? { tone: "progress" as const, label: "Retrying" }
                  : DOCUMENT_STATUS[doc.status];
                return (
                  <tr key={doc.id}>
                    <td>
                      <span className="file-cell">
                        <span className="file-icon">
                          <FileTextIcon size={16} />
                        </span>
                        <span className="file-name" title={doc.filename}>
                          {doc.filename}
                        </span>
                      </span>
                    </td>
                    <td className="col-size">{formatBytes(doc.size_bytes)}</td>
                    <td className="col-date">{formatDateTime(doc.created_at)}</td>
                    <td>
                      <StatusBadge tone={status.tone} label={status.label} />
                      {(doc.status === "failed" || retrying) && doc.error && (
                        <p className="status-error">
                          {userFacingError(doc.error)}
                          {retrying && " It will be retried automatically."}
                        </p>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {documents && documents.length < documentTotal && (
        <button
          type="button"
          className="button button-secondary"
          disabled={loadingDocuments || uploading}
          onClick={() => setDocumentPages((count) => count + 1)}
        >
          {loadingDocuments ? "Loading…" : "Load more documents"}
        </button>
      )}
    </section>
  );
}

/* ---------------- Page ---------------- */

export default function CollectionsPage() {
  const { collectionId } = useParams();
  const navigate = useNavigate();
  const [collections, setCollections] = useState<Collection[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const loadCollections = useCallback(async () => {
    try {
      const page = await collectionsApi.list();
      const items = [...page.items];
      for (let offset = page.limit; offset < page.total;) {
        const next = await collectionsApi.list(offset);
        items.push(...next.items);
        if (!next.items.length) break;
        offset += next.limit;
      }
      setCollections([...new Map(items.map((collection) => [collection.id, collection])).values()]);
      setListError(null);
    } catch (err) {
      setListError(errorMessage(err, "Could not load your collections."));
    }
  }, []);

  useEffect(() => {
    void loadCollections();
  }, [loadCollections]);

  // Deep link: /collections opens the first collection.
  if (collections && collections.length > 0 && !collectionId) {
    return <Navigate to={`/collections/${collections[0].id}`} replace />;
  }

  const selected = collections?.find((c) => c.id === collectionId);

  function onCreated(collection: Collection) {
    setCollections((prev) => [collection, ...(prev ?? [])]);
    setCreating(false);
    navigate(`/collections/${collection.id}`);
  }

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Collections</h1>
          <p className="page-subtitle">
            Group internal documents by topic. Research runs on one collection at a time.
          </p>
        </div>
      </header>

      {listError && (
        <div role="alert" className="form-error">
          <AlertCircleIcon />
          <span>{listError}</span>
          <button type="button" className="link-button" onClick={() => void loadCollections()}>
            Retry
          </button>
        </div>
      )}

      {collections === null && !listError && <div className="skeleton skeleton-page" />}

      {collections && collections.length === 0 && !creating && (
        <div className="card">
          <EmptyState
            icon={<FolderIcon size={24} />}
            title={collectionId ? "Collection not found" : "No collections yet"}
            description={
              collectionId
                ? "It may have been deleted, or it belongs to another account. Create a collection to get started."
                : "Create a collection, then upload PDF files into it."
            }
            action={
              <button
                type="button"
                className="button button-primary"
                onClick={() => setCreating(true)}
              >
                <PlusIcon />
                New collection
              </button>
            }
          />
        </div>
      )}

      {collections && (collections.length > 0 || creating) && (
        <div className="collections-layout">
          <aside className="card collections-sidebar" aria-label="Your collections">
            <div className="sidebar-header">
              <h2>Your collections</h2>
              {!creating && (
                <button
                  type="button"
                  className="button button-secondary button-sm"
                  onClick={() => setCreating(true)}
                >
                  <PlusIcon size={16} />
                  New
                </button>
              )}
            </div>

            {creating && (
              <CreateCollectionForm onCreated={onCreated} onCancel={() => setCreating(false)} />
            )}

            <nav className="collection-list">
              {collections.map((c) => (
                <NavLink key={c.id} to={`/collections/${c.id}`} className="collection-item">
                  <span className="collection-item-icon">
                    <FolderIcon size={16} />
                  </span>
                  <span className="collection-item-name">{c.name}</span>
                  <span className="collection-item-count">{c.document_count}</span>
                </NavLink>
              ))}
            </nav>
          </aside>

          {selected ? (
            <CollectionDetail
              key={selected.id}
              collection={selected}
              onDocumentsChanged={() => void loadCollections()}
            />
          ) : (
            <div className="card">
              <EmptyState
                icon={<FolderIcon size={24} />}
                title={collectionId ? "Collection not found" : "Create your first collection"}
                description={
                  collectionId
                    ? "It may have been deleted, or it belongs to another account."
                    : "Give it a name, then upload documents into it."
                }
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
