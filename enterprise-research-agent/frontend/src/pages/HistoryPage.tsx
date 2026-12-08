import { type FormEvent, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { researchApi } from "../api/research";
import type { Page, ResearchJob } from "../api/client";
import { errorMessage } from "../lib/errors";
import { formatDateTime } from "../lib/format";
import { StatusBadge, type StatusTone } from "../components/StatusBadge";

const PAGE_SIZE = 20;
const STATUS_LABELS: Record<ResearchJob["status"], string> = {
  queued: "Queued", running: "Running", succeeded: "Completed", failed: "Failed", cancelled: "Cancelled",
};
const STATUS_TONES: Record<ResearchJob["status"], StatusTone> = {
  queued: "neutral", running: "progress", succeeded: "success", failed: "danger", cancelled: "neutral",
};

export default function HistoryPage() {
  const [params, setParams] = useSearchParams();
  const q = (params.get("q") ?? "").trim().slice(0, 200);
  const rawOffset = Number(params.get("offset") ?? 0);
  const offset = Number.isSafeInteger(rawOffset) && rawOffset >= 0 ? rawOffset : 0;
  const [draft, setDraft] = useState(q);
  const [data, setData] = useState<Page<ResearchJob> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => { setDraft(q); }, [q]);

  function pageParams(nextOffset: number) {
    const next = new URLSearchParams();
    if (q) next.set("q", q);
    if (nextOffset) next.set("offset", String(nextOffset));
    return next;
  }

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    researchApi.list(q, PAGE_SIZE, offset).then((page) => {
      if (cancelled) return;
      if (offset > 0 && offset >= page.total) {
        const last = Math.max(0, Math.floor((page.total - 1) / PAGE_SIZE) * PAGE_SIZE);
        const next = new URLSearchParams();
        if (q) next.set("q", q);
        if (last) next.set("offset", String(last));
        cancelled = true;
        setParams(next, { replace: true });
      } else setData(page);
    }).catch((err: unknown) => {
      if (!cancelled) {
        setData(null);
        setError(errorMessage(err, "Could not load research history."));
      }
    }).finally(() => {
      if (!cancelled) setLoading(false);
    });
    return () => { cancelled = true; };
  }, [q, offset, refresh, setParams]);

  function search(event: FormEvent) {
    event.preventDefault();
    const term = draft.trim();
    setParams(term ? { q: term } : {});
    if (term === q && offset === 0) setRefresh((n) => n + 1);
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
          {data.items.length === 0 ? <p role="status">{q ? "No questions match your search." : "No research jobs yet."}</p> : <>
            <div className="history-table-wrap">
              <table className="documents-table">
                <caption>Your research jobs, newest first</caption>
                <thead><tr><th>Question</th><th>Status</th><th>Created</th></tr></thead>
                <tbody>{data.items.map((job) => <tr key={job.job_id}>
                  <td><Link to={`/research/${job.job_id}`}>{job.question}</Link></td>
                  <td><StatusBadge tone={STATUS_TONES[job.status]} label={STATUS_LABELS[job.status]} /></td><td>{formatDateTime(job.created_at)}</td>
                </tr>)}</tbody>
              </table>
            </div>
            <p role="status">{offset + 1}–{offset + data.items.length} of {data.total}</p>
          </>}
          {(data.total > PAGE_SIZE || offset > 0) && <nav className="history-pagination" aria-label="History pages">
            <button type="button" className="button button-secondary" disabled={offset === 0}
              onClick={() => setParams(pageParams(Math.max(0, offset - PAGE_SIZE)))}>Previous</button>
            <button type="button" className="button button-secondary" disabled={offset + PAGE_SIZE >= data.total}
              onClick={() => setParams(pageParams(offset + PAGE_SIZE))}>Next</button>
          </nav>}
        </>}
      </section>
    </div>
  );
}
