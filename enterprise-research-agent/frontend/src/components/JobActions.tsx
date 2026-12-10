import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { api, ApiError, type ResearchJob } from "../api/client";
import type { ResearchAccepted } from "../api/research";
import { errorMessage } from "../lib/errors";

export function JobActions({ job, onRefresh }: { job: ResearchJob; onRefresh: () => Promise<void> }) {
  const navigate = useNavigate();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const active = job.status === "queued" || job.status === "running";
  if (!active && job.status !== "failed") return null;

  async function submit() {
    if (pending || (active && !window.confirm("Cancel this research job?"))) return;
    setPending(true);
    setError(null);
    try {
      const result = await api<ResearchJob | ResearchAccepted>(
        `/v1/research/${job.job_id}/${active ? "cancel" : "retry"}`, { method: "POST" },
      );
      if (result.job_id !== job.job_id) navigate(`/research/${result.job_id}`);
      else await onRefresh();
    } catch (err) {
      setError(errorMessage(err, "Could not update this research job."));
      // A concurrent worker or browser tab may have finished/deleted this job.
      // Refresh its state; never repeat the POST automatically.
      if (err instanceof ApiError && (err.status === 409 || err.status === 404)) {
        await onRefresh().catch(() => undefined);
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="job-actions">
      <button type="button" className="button button-secondary" disabled={pending} onClick={() => void submit()}>
        {pending ? "Updating…" : active ? "Cancel job" : "Retry job"}
      </button>
      {error && <p role="alert" className="form-error">{error}</p>}
    </div>
  );
}
