import { useEffect, useRef, useState } from "react";

import { ApiError, type Citation } from "../api/client";
import { type Chunk, researchApi } from "../api/research";
import { errorMessage } from "../lib/errors";
import { AlertCircleIcon, FileTextIcon, QuoteIcon, XIcon } from "./icons";

function sourceLocation(c: { page?: number | null; section?: string | null }): string {
  return [c.page != null ? `Page ${c.page}` : null, c.section].filter(Boolean).join(" · ");
}

function SourcePassage({ citation, onClose }: { citation: Citation; onClose: () => void }) {
  const [chunk, setChunk] = useState<Chunk | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const ref = useRef<HTMLElement>(null);

  // On narrow screens the panel sits below the report; bring the passage into view.
  useEffect(() => {
    if (!window.matchMedia?.("(max-width: 960px)").matches) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    ref.current?.scrollIntoView?.({ behavior: reduce ? "auto" : "smooth", block: "start" });
  }, []);

  useEffect(() => {
    let cancelled = false;
    researchApi
      .getChunk(citation.chunk_id)
      .then((c) => {
        if (!cancelled) setChunk(c);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 501) setUnavailable(true);
        else setError(errorMessage(err, "Could not load the source passage."));
      });
    return () => {
      cancelled = true;
    };
  }, [citation.chunk_id]);

  return (
    <section ref={ref} className="passage" aria-labelledby="passage-title" aria-live="polite">
      <header className="passage-header">
        <span className="cite-chip is-active" aria-hidden="true">
          {citation.marker.replace(/[[\]]/g, "")}
        </span>
        <div className="passage-source">
          <h3 id="passage-title">{citation.filename}</h3>
          {sourceLocation(citation) && <p>{sourceLocation(citation)}</p>}
        </div>
        <button
          type="button"
          className="icon-button"
          aria-label="Close source"
          onClick={onClose}
        >
          <XIcon size={16} />
        </button>
      </header>

      {error && (
        <div role="alert" className="form-error">
          <AlertCircleIcon />
          <span>{error}</span>
        </div>
      )}
      {unavailable && <p role="status" className="muted">Source preview isn't available yet.</p>}
      {!chunk && !error && !unavailable && <div className="skeleton skeleton-passage" />}
      {chunk && (
        <blockquote className="passage-text">
          <QuoteIcon size={18} className="passage-quote" />
          {chunk.text}
        </blockquote>
      )}
    </section>
  );
}

interface SourcesPanelProps {
  citations: Citation[];
  selected: Citation | null;
  onSelect: (citation: Citation | null) => void;
}

/** Right-hand column of a finished report: the cited documents and the selected passage. */
export function SourcesPanel({ citations, selected, onSelect }: SourcesPanelProps) {
  return (
    <aside className="card sources-panel" aria-label="Sources">
      {selected ? (
        <SourcePassage key={selected.chunk_id} citation={selected} onClose={() => onSelect(null)} />
      ) : (
        <p className="sources-hint">
          Select a numbered citation in the report to read the passage it comes from.
        </p>
      )}

      <div className="sources-list">
        <h3 className="sources-title">Sources ({citations.length})</h3>
        <ul>
          {citations.map((c) => (
            <li key={c.marker}>
              <button
                type="button"
                className={`source-item${selected?.marker === c.marker ? " is-active" : ""}`}
                onClick={() => onSelect(c)}
              >
                <span className="source-item-marker">{c.marker.replace(/[[\]]/g, "")}</span>
                <span className="source-item-body">
                  <span className="source-item-name">
                    <FileTextIcon size={14} />
                    {c.filename}
                  </span>
                  {sourceLocation(c) && <span className="source-item-meta">{sourceLocation(c)}</span>}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </aside>
  );
}
