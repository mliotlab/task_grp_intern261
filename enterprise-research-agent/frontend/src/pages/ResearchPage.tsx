import { type FormEvent, useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { ApiError, type Citation, type JobStatus, type ResearchJob } from "../api/client";
import { type Collection, collectionsApi } from "../api/collections";
import { QUESTION_MAX, QUESTION_MIN, researchApi } from "../api/research";
import { EmptyState } from "../components/EmptyState";
import {
  AlertCircleIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
  FolderIcon,
  SearchIcon,
} from "../components/icons";
import { ReportView } from "../components/ReportView";
import { SourcesPanel } from "../components/SourcesPanel";
import { StatusBadge, type StatusTone } from "../components/StatusBadge";
import { StepProgress } from "../components/StepProgress";
import { usePolling } from "../hooks/usePolling";
import { errorMessage } from "../lib/errors";
import { formatDateTime, pluralize } from "../lib/format";

const JOB_STATUS: Record<JobStatus, { tone: StatusTone; label: string }> = {
  queued: { tone: "neutral", label: "Queued" },
  running: { tone: "progress", label: "Running" },
  succeeded: { tone: "success", label: "Completed" },
  failed: { tone: "danger", label: "Failed" },
  cancelled: { tone: "neutral", label: "Cancelled" },
};

const isActive = (status: JobStatus) => status === "queued" || status === "running";

/**
 * A failed attempt that will be retried goes back to `queued` and keeps its `error` and steps
 * until the worker claims the next attempt (ERA-44 Part B). Only `status` says the job is over.
 */
const isRetrying = (job: ResearchJob) => job.status === "queued" && job.error != null;

/* ---------------- Ask a question (FR-03) ---------------- */

function NewResearch() {
  const navigate = useNavigate();
  const [collections, setCollections] = useState<Collection[] | null>(null);
  const [collectionId, setCollectionId] = useState("");
  const [question, setQuestion] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    collectionsApi
      .list()
      .then((page) => {
        setCollections(page.items);
        const firstWithDocs = page.items.find((c) => c.document_count > 0) ?? page.items[0];
        if (firstWithDocs) setCollectionId(firstWithDocs.id);
      })
      .catch((err: unknown) => setError(errorMessage(err, "Could not load your collections.")));
  }, []);

  const length = question.trim().length;
  const tooShort = length < QUESTION_MIN;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (tooShort || !collectionId) return;
    setSubmitting(true);
    setError(null);
    try {
      const accepted = await researchApi.create({
        question: question.trim(),
        collection_id: collectionId,
      });
      navigate(`/research/${accepted.job_id}`);
    } catch (err) {
      setError(errorMessage(err, "Could not start the research job."));
      setSubmitting(false);
    }
  }

  return (
    <div className="page research-new">
      <header className="page-header">
        <div>
          <h1>Research</h1>
          <p className="page-subtitle">
            Ask a question. The agent splits it into sub-questions, reads the most relevant
            passages and writes a report with citations.
          </p>
        </div>
      </header>

      {collections === null && !error && <div className="skeleton skeleton-page" />}

      {collections && collections.length === 0 && (
        <div className="card">
          <EmptyState
            icon={<FolderIcon size={24} />}
            title="Add documents first"
            description="Research runs over a collection. Create one and upload a few documents."
            action={
              <Link to="/collections" className="button button-primary">
                Go to collections
                <ArrowRightIcon size={16} />
              </Link>
            }
          />
        </div>
      )}

      {collections && collections.length > 0 && (
        <form className="card research-form" onSubmit={onSubmit}>
          <div className="field">
            <label htmlFor="question">Research question</label>
            <textarea
              id="question"
              rows={4}
              value={question}
              maxLength={QUESTION_MAX}
              placeholder="e.g. What does NIST SP 800-53 require for managing privileged accounts?"
              onChange={(e) => setQuestion(e.target.value)}
              aria-describedby="question-hint"
              required
              autoFocus
            />
            <p id="question-hint" className="field-hint field-hint-split">
              <span>
                {tooShort && length > 0
                  ? `Add at least ${QUESTION_MIN - length} more characters.`
                  : "Be specific: name the topic, policy or time period you care about."}
              </span>
              <span>
                {length}/{QUESTION_MAX}
              </span>
            </p>
          </div>

          <div className="field">
            <label htmlFor="collection">Collection</label>
            <select
              id="collection"
              value={collectionId}
              onChange={(e) => setCollectionId(e.target.value)}
              required
            >
              {collections.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({pluralize(c.document_count, "document")})
                </option>
              ))}
            </select>
          </div>

          {error && (
            <div role="alert" className="form-error">
              <AlertCircleIcon />
              <span>{error}</span>
            </div>
          )}

          <div className="form-actions">
            <button
              type="submit"
              className="button button-primary"
              disabled={submitting || tooShort || !collectionId}
            >
              {submitting ? <span className="spinner" aria-hidden="true" /> : <SearchIcon />}
              {submitting ? "Starting…" : "Start research"}
            </button>
          </div>
        </form>
      )}

      {error && collections === null && (
        <div role="alert" className="form-error">
          <AlertCircleIcon />
          <span>{error}</span>
        </div>
      )}
    </div>
  );
}

/* ---------------- Follow a job and read the report (FR-04..06) ---------------- */

function ResearchJobView({ jobId }: { jobId: string }) {
  const [job, setJob] = useState<ResearchJob | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Citation | null>(null);

  const load = useCallback(async () => {
    try {
      setJob(await researchApi.get(jobId));
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setNotFound(true);
      else setError(errorMessage(err, "Could not load this research job."));
      throw err;
    }
  }, [jobId]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  usePolling(load, job !== null && isActive(job.status));

  const back = (
    <Link to="/research" className="back-link">
      <ArrowLeftIcon size={16} />
      New research
    </Link>
  );

  if (notFound) {
    return (
      <div className="page">
        {back}
        <div className="card">
          <EmptyState
            icon={<SearchIcon size={24} />}
            title="Report not found"
            description="It may have been deleted, or it belongs to another account."
          />
        </div>
      </div>
    );
  }

  if (!job) {
    return (
      <div className="page">
        {back}
        {error ? (
          <div role="alert" className="form-error">
            <AlertCircleIcon />
            <span>{error}</span>
          </div>
        ) : (
          <div className="skeleton skeleton-page" />
        )}
      </div>
    );
  }

  const retrying = isRetrying(job);
  const status = retrying ? { tone: "progress" as const, label: "Retrying" } : JOB_STATUS[job.status];
  const finished = job.status === "succeeded" && job.report_markdown;

  return (
    <div className="page research-job">
      {back}

      <header className="job-header">
        <div className="job-header-meta">
          <StatusBadge tone={status.tone} label={status.label} />
          <span>Started {formatDateTime(job.created_at)}</span>
        </div>
        <h1 className="job-question">{job.question}</h1>
      </header>

      {!finished && (
        <section className="card job-progress" aria-live="polite">
          <h2>
            {retrying ? "Retrying after an error" : isActive(job.status) ? "Working on it" : "Progress"}
          </h2>
          {retrying && (
            <div role="status" className="form-notice">
              <AlertCircleIcon />
              <span>
                The previous attempt failed: {job.error} It will be retried automatically.
              </span>
            </div>
          )}
          {isActive(job.status) && !retrying && (
            <p className="muted">
              This usually takes under a minute. You can leave this page; the job keeps running.
            </p>
          )}
          <StepProgress steps={job.steps} jobStatus={job.status} />
          {job.status === "failed" && (
            <div role="alert" className="form-error">
              <AlertCircleIcon />
              <span>{job.error ?? "The research job failed."}</span>
            </div>
          )}
          {job.status === "cancelled" && <p className="muted">This job was cancelled.</p>}
        </section>
      )}

      {finished && (
        <div className="report-layout">
          <article className="card report-card" aria-label="Report">
            <ReportView
              markdown={job.report_markdown!}
              citations={job.citations}
              selectedMarker={selected?.marker ?? null}
              onSelectCitation={setSelected}
            />
          </article>
          <SourcesPanel citations={job.citations} selected={selected} onSelect={setSelected} />
        </div>
      )}

      {error && (
        <div role="alert" className="form-error">
          <AlertCircleIcon />
          <span>{error}</span>
        </div>
      )}
    </div>
  );
}

export default function ResearchPage() {
  const { jobId } = useParams();
  return jobId ? <ResearchJobView key={jobId} jobId={jobId} /> : <NewResearch />;
}
