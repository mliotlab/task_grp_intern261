import { type FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { researchApi } from "../api/research";
import type { Page, ResearchJob } from "../api/client";
import { errorMessage } from "../lib/errors";
import { formatDateTime } from "../lib/format";

const PAGE_SIZE = 20;
const STATUS_LABELS: Record<ResearchJob["status"], string> = {
  queued: "Queued", running: "Running", succeeded: "Completed", failed: "Failed", cancelled: "Cancelled",
};

export default function HistoryPage() {
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState({ q: "", offset: 0 });
  const [data, setData] = useState<Page<ResearchJob> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    researchApi.list(query.q, PAGE_SIZE, query.offset).then((page) => {
      if (!cancelled) setData(page);
    }).catch((err: unknown) => {
      if (!cancelled) {
        setData(null);
        setError(errorMessage(err, "Could not load research history."));
      }
    }).finally(() => {
      if (!cancelled) setLoading(false);
    });
    return () => { cancelled = true; };
  }, [query, refresh]);

  function search(event: FormEvent) {
    event.preventDefault();
    setQuery({ q: draft.trim(), offset: 0 });
  }

  return (
    <div className="page">
      <header className="page-header">
        <div><h1>Research history</h1><p className="page-subtitle">Find and reopen your previous research.</p></div>
        <Link to="/research" className="button button-primary">New research</Link>
      </header>
      <section className="card" aria-label="Research history" aria-busy={loading}>
        <form className="history-search" onSubmit={search}>
          <div className="field">
            <label htmlFor="history-query">Search questions</label>
            <input id="history-query" value={draft} maxLength={200} onChange={(e) => setDraft(e.target.value)} />
          </div>
          <button className="button button-primary" type="submit">Search</button>
        </form>
        {loading && <p role="status">Loading history…</p>}
        {error && <div role="alert" className="form-error">
          <span>{error}</span>
          <button type="button" className="button button-secondary" onClick={() => setRefresh((n) => n + 1)}>Try again</button>
        </div>}
        {!loading && data && <>
          {data.items.length === 0 ? <p role="status">{query.q ? "No questions match your search." : "No research jobs yet."}</p> : <>
            <div className="history-table-wrap">
              <table className="documents-table">
                <caption>Your research jobs, newest first</caption>
                <thead><tr><th>Question</th><th>Status</th><th>Created</th></tr></thead>
                <tbody>{data.items.map((job) => <tr key={job.job_id}>
                  <td><Link to={`/research/${job.job_id}`}>{job.question}</Link></td>
                  <td>{STATUS_LABELS[job.status]}</td><td>{formatDateTime(job.created_at)}</td>
                </tr>)}</tbody>
              </table>
            </div>
            <p role="status">{query.offset + 1}–{query.offset + data.items.length} of {data.total}</p>
          </>}
          <nav className="history-pagination" aria-label="History pages">
            <button type="button" className="button button-secondary" disabled={query.offset === 0}
              onClick={() => setQuery({ ...query, offset: Math.max(0, query.offset - PAGE_SIZE) })}>Previous</button>
            <button type="button" className="button button-secondary" disabled={query.offset + PAGE_SIZE >= data.total}
              onClick={() => setQuery({ ...query, offset: query.offset + PAGE_SIZE })}>Next</button>
          </nav>
        </>}
      </section>
    </div>
  );
}
