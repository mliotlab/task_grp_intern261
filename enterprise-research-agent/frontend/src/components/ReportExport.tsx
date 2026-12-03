import { useState } from "react";

import type { ResearchJob } from "../api/client";
import { reportMarkdown, sourceLabel } from "../lib/reportExport";
import "./report-print.css";

export function ReportExport({ job }: { job: ResearchJob }) {
  const [error, setError] = useState<string | null>(null);
  if (job.status !== "succeeded" || !job.report_markdown) return null;
  const filename = `research-${job.job_id.replace(/[^a-zA-Z0-9-]/g, "")}`;

  function markdown() {
    setError(null);
    try {
      const url = URL.createObjectURL(new Blob([reportMarkdown(job)], { type: "text/markdown;charset=utf-8" }));
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${filename}.md`;
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setError("Could not download Markdown. Please try again.");
    }
  }

  function pdf() {
    setError(null);
    const title = document.title;
    document.title = filename;
    try { window.print(); }
    catch { setError("Could not open printing. Please try again."); }
    finally { document.title = title; }
  }

  return <>
    <div className="report-exports">
      <div className="form-actions">
        <button type="button" className="button button-secondary" onClick={markdown}>Export Markdown</button>
        <button type="button" className="button button-secondary" onClick={pdf} aria-describedby="pdf-export-hint">Export PDF</button>
      </div>
      <p id="pdf-export-hint" className="field-hint">Choose Save as PDF in the print dialog.</p>
      {error && <p role="alert" className="form-error">{error}</p>}
    </div>
    <section className="print-sources" aria-label="Exported sources">
      <h2>Sources</h2>
      <ul>{job.citations.map((citation) => <li key={citation.marker}>{sourceLabel(citation)}</li>)}</ul>
    </section>
  </>;
}
