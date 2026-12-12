import { fireEvent, render, screen } from "@testing-library/react";

import type { ResearchJob } from "../api/client";
import { ReportExport } from "./ReportExport";
import { reportMarkdown } from "../lib/reportExport";

const job: ResearchJob = {
  job_id: "j1", question: "Chính sách tài khoản?", status: "succeeded", steps: [],
  report_markdown: "## Tóm tắt\n\nYêu cầu MFA [1].\n\n## Kết luận\n\nKiểm tra định kỳ.",
  citations: [{ marker: "[1]", filename: "Quy định.pdf", document_id: "d1", chunk_id: "c1", page: 4 }],
  created_at: "2026-12-03T01:00:00Z", updated_at: "2026-12-03T01:00:00Z",
};

afterEach(() => {
  vi.runOnlyPendingTimers();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
beforeEach(() => { vi.useFakeTimers(); });

it("preserves Vietnamese Markdown and appends source metadata", () => {
  const result = reportMarkdown(job);
  expect(result).toContain(job.report_markdown);
  expect(result).toContain("# Chính sách tài khoản?");
  expect(result).toContain("Quy định.pdf (page 4)");
  expect(result).not.toContain("undefined");
});

it("escapes question and source metadata in exported Markdown", () => {
  const result = reportMarkdown({ ...job, question: "<script>\n# heading",
    citations: [{ ...job.citations[0], filename: "[fake](https://example.com).md", page: null, section: "Điều 2" }] });
  expect(result).toContain("\\<script\\> \\# heading");
  expect(result).toContain("\\[fake\\](https://example.com).md (Điều 2)");
});

it("downloads a Markdown file and releases its object URL", () => {
  const create = vi.fn().mockReturnValue("blob:test");
  const revoke = vi.fn();
  vi.stubGlobal("URL", Object.assign(class extends URL {}, { createObjectURL: create, revokeObjectURL: revoke }));
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    expect(this.download).toBe("research-j1.md");
    expect(this.href).toBe("blob:test");
  });
  render(<ReportExport job={job} />);
  fireEvent.click(screen.getByRole("button", { name: "Export Markdown" }));
  expect(click).toHaveBeenCalledTimes(1);
  expect(create.mock.calls[0][0].type).toBe("text/markdown;charset=utf-8");
  expect(document.querySelector("a[download]")).toBeNull();
  vi.runOnlyPendingTimers();
  expect(revoke).toHaveBeenCalledWith("blob:test");
});

it("opens printing with a useful filename and restores the page title", () => {
  const title = document.title;
  const print = vi.spyOn(window, "print").mockImplementation(() => {
    expect(document.title).toBe("research-j1");
  });
  render(<ReportExport job={job} />);
  fireEvent.click(screen.getByRole("button", { name: "Export PDF" }));
  expect(print).toHaveBeenCalledTimes(1);
  expect(document.title).toBe("research-j1");
  expect(screen.getByRole("button", { name: "Export PDF" })).toBeDisabled();
  fireEvent(window, new Event("afterprint"));
  expect(document.title).toBe(title);
});

it("exports an abstention report without an empty Sources section", () => {
  const withoutSources = { ...job, citations: [], report_markdown: "No supporting evidence.\n\n" };
  expect(reportMarkdown(withoutSources)).toBe("# Chính sách tài khoản?\n\nNo supporting evidence.\n");
  render(<ReportExport job={withoutSources} />);
  expect(screen.getByRole("button", { name: "Export PDF" })).toBeEnabled();
  expect(screen.queryByRole("region", { name: "Exported sources" })).toBeNull();
});

it("cleans up an asynchronous print session on unmount", () => {
  const title = document.title;
  const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
  const view = render(<ReportExport job={job} />);
  const button = screen.getByRole("button", { name: "Export PDF" });
  fireEvent.click(button);
  fireEvent.click(button);
  expect(print).toHaveBeenCalledTimes(1);
  view.unmount();
  expect(document.title).toBe(title);
});

it("recovers from a print failure without leaving the title changed", () => {
  const title = document.title;
  vi.spyOn(window, "print").mockImplementation(() => { throw new Error("printing disabled"); });
  render(<ReportExport job={job} />);
  fireEvent.click(screen.getByRole("button", { name: "Export PDF" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Could not open printing");
  expect(document.title).toBe(title);
});

it.each(["running", "failed", "cancelled"] as const)("does not export a %s job", (status) => {
  render(<ReportExport job={{ ...job, status }} />);
  expect(screen.queryByRole("button")).toBeNull();
});

it.each([null, "", " \n\t"])("does not export an empty succeeded report (%j)", (report_markdown) => {
  render(<ReportExport job={{ ...job, report_markdown }} />);
  expect(screen.queryByRole("button")).toBeNull();
});
