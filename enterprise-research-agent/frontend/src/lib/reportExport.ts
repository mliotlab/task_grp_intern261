import type { Citation, ResearchJob } from "../api/client";

export function sourceLabel(citation: Citation): string {
  const location = [citation.page != null ? `page ${citation.page}` : null, citation.section].filter(Boolean).join(", ");
  return `${citation.marker} ${citation.filename}${location ? ` (${location})` : ""}`;
}

function escapeMarkdown(text: string): string {
  return text.replace(/[\r\n]+/g, " ").replace(/([\\`*_{}[\]<>#])/g, "\\$1");
}

export function reportMarkdown(job: ResearchJob): string {
  const sources = job.citations.map((citation) => `- ${escapeMarkdown(sourceLabel(citation))}`).join("\n");
  const report = `# ${escapeMarkdown(job.question)}\n\n${(job.report_markdown ?? "").trimEnd()}`;
  return `${report}${sources ? `\n\n## Sources\n\n${sources}` : ""}\n`;
}
