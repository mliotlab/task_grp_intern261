import type { JobStatus, ResearchStep } from "../api/client";
import { AlertCircleIcon, CheckIcon } from "./icons";

/**
 * Steps of backend/workers/research/pipeline.py, in order, with user-facing labels.
 * `optional` steps (plan, extract) are not run by the Sprint 2 pipeline, so they are only
 * shown once the API reports them; otherwise they would look stuck forever.
 */
const PIPELINE_STEPS: { name: string; label: string; optional?: boolean }[] = [
  { name: "plan", label: "Plan sub-questions", optional: true },
  { name: "retrieve", label: "Retrieve passages" },
  { name: "extract", label: "Extract findings", optional: true },
  { name: "write", label: "Write report" },
  { name: "verify_citations", label: "Verify citations" },
];

type StepState = "done" | "current" | "failed" | "pending";

const DONE = new Set(["done", "succeeded", "completed"]);
const FAILED = new Set(["failed", "error"]);

function formatDuration(ms?: number | null): string | null {
  if (ms == null) return null;
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

interface StepProgressProps {
  steps: ResearchStep[];
  jobStatus: JobStatus;
}

/** FR-04: shows which pipeline steps have completed and which one is running. */
export function StepProgress({ steps, jobStatus }: StepProgressProps) {
  const byName = new Map(steps.map((s) => [s.name, s]));
  // Steps the API reports that this UI does not know yet are still shown, after the known ones.
  const ordered = [
    ...PIPELINE_STEPS.filter((p) => !p.optional || byName.has(p.name)),
    ...steps
      .filter((s) => !PIPELINE_STEPS.some((p) => p.name === s.name))
      .map((s) => ({ name: s.name, label: s.name.replace(/_/g, " ") })),
  ];
  // While a job is queued (first run or waiting for a retry) no step is running yet. Steps kept
  // from a failed attempt stay visible, dimmed, until the worker claims the job and resets them.
  const running = jobStatus === "running";
  const previousAttempt = jobStatus === "queued" && steps.length > 0;
  let currentAssigned = false;

  return (
    <ol
      className={`steps${previousAttempt ? " steps-previous" : ""}`}
      aria-label={previousAttempt ? "Previous attempt" : "Research progress"}
    >
      {ordered.map(({ name, label }) => {
        const step = byName.get(name);
        let state: StepState = "pending";
        if (step && DONE.has(step.status)) state = "done";
        else if (step && FAILED.has(step.status)) state = "failed";
        else if (running && !currentAssigned) {
          state = "current";
          currentAssigned = true;
        }
        if (jobStatus === "failed" && state === "current") state = "failed";
        const duration = state === "done" ? formatDuration(step?.duration_ms) : null;

        return (
          <li key={name} className={`step step-${state}`}>
            <span className="step-marker" aria-hidden="true">
              {state === "done" && <CheckIcon size={14} />}
              {state === "failed" && <AlertCircleIcon size={14} />}
              {state === "current" && <span className="spinner spinner-primary spinner-xs" />}
            </span>
            <span className="step-label">{label}</span>
            <span className="visually-hidden">
              {state === "done" ? "completed" : state === "current" ? "in progress" : state}
            </span>
            {duration && <span className="step-duration">{duration}</span>}
          </li>
        );
      })}
    </ol>
  );
}
