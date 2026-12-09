import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";

import App from "../App";
import { API_URL, auth, type JobStatus, type ResearchJob } from "../api/client";
import { DEMO_USER, mockTokenFor } from "../mocks/handlers";
import { server } from "../mocks/server";
import { JobActions } from "./JobActions";

function job(status: JobStatus): ResearchJob {
  return { job_id: "j1", question: "Privileged account policy?", status, steps: [], citations: [],
    created_at: "2026-12-03T01:00:00Z", updated_at: "2026-12-03T01:00:00Z" };
}

beforeEach(() => {
  auth.token = mockTokenFor(DEMO_USER.email);
  vi.spyOn(window, "confirm").mockReturnValue(true);
});
afterEach(() => { vi.restoreAllMocks(); });

function openJob() {
  render(<MemoryRouter initialEntries={["/research/j1"]}
    future={{ v7_startTransition: true, v7_relativeSplatPath: true }}><App /></MemoryRouter>);
}

it("confirms cancellation, prevents duplicate POSTs and loads cancelled state", async () => {
  let status: JobStatus = "running";
  let posts = 0;
  server.use(
    http.get(`${API_URL}/v1/research/j1`, () => HttpResponse.json(job(status))),
    http.post(`${API_URL}/v1/research/j1/cancel`, async () => {
      posts++;
      await delay(60);
      status = "cancelled";
      return HttpResponse.json(job(status));
    }),
  );
  openJob();
  const cancel = await screen.findByRole("button", { name: "Cancel job" });
  vi.mocked(window.confirm).mockReturnValueOnce(false);
  fireEvent.click(cancel);
  expect(posts).toBe(0);
  fireEvent.click(cancel);
  expect(cancel).toBeDisabled();
  fireEvent.click(cancel);
  expect(await screen.findByText("This job was cancelled.")).toBeInTheDocument();
  expect(posts).toBe(1);
  expect(screen.queryByRole("button", { name: "Cancel job" })).toBeNull();
});

it("retries a failed job and returns to active polling", async () => {
  let status: JobStatus = "failed";
  server.use(
    http.get(`${API_URL}/v1/research/j1`, () => HttpResponse.json({ ...job(status), processing_ms: 2500,
      finished_at: status === "failed" ? "2026-12-03T01:00:04Z" : null })),
    http.post(`${API_URL}/v1/research/j1/retry`, () => {
      status = "queued";
      return HttpResponse.json({ job_id: "j1", status }, { status: 202 });
    }),
  );
  openJob();
  expect(await screen.findByText("Worker time 2.5 s")).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "Retry job" }));
  expect(await screen.findByRole("button", { name: "Cancel job" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Retry job" })).toBeNull();
  expect(screen.queryByText(/Worker time/)).toBeNull();
});

it.each([404, 409])("refreshes after HTTP %s and never automatically retries the POST", async (status) => {
  let calls = 0;
  const refresh = vi.fn().mockResolvedValue(undefined);
  server.use(http.post(`${API_URL}/v1/research/j1/retry`, () => {
    calls++;
    return HttpResponse.json({ error: { code: "job_changed", message: "This job is no longer retryable" } }, { status });
  }));
  render(<MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
    <JobActions job={job("failed")} onRefresh={refresh} /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Retry job" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("This job is no longer retryable");
  await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
  expect(calls).toBe(1);
});

it("returns to sign-in when the session expires during cancellation", async () => {
  server.use(
    http.get(`${API_URL}/v1/research/j1`, () => HttpResponse.json(job("running"))),
    http.post(`${API_URL}/v1/research/j1/cancel`, () => HttpResponse.json(
      { error: { code: "unauthorized", message: "Token expired" } }, { status: 401 },
    )),
  );
  openJob();
  fireEvent.click(await screen.findByRole("button", { name: "Cancel job" }));
  expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
  expect(auth.token).toBeNull();
  expect(screen.queryByText("Privileged account policy?")).toBeNull();
});

it.each(["succeeded", "cancelled"] as const)("has no job control for %s", (status) => {
  render(<MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
    <JobActions job={job(status)} onRefresh={vi.fn()} /></MemoryRouter>);
  expect(screen.queryByRole("button")).toBeNull();
});

it("shows the API's job timing without deriving it from updated_at", async () => {
  server.use(http.get(`${API_URL}/v1/research/j1`, () => HttpResponse.json({
    ...job("cancelled"), started_at: "2026-12-03T01:00:01Z", finished_at: "2026-12-03T01:00:04Z",
    processing_ms: 2500, updated_at: "2099-01-01T00:00:00Z",
  })));
  openJob();
  expect(await screen.findByText("Worker time 2.5 s")).toBeInTheDocument();
  expect(screen.queryByText(/2099/)).toBeNull();
});

it.each(["queued", "running"] as const)("hides unfinalized worker timing for %s", async (status) => {
  server.use(http.get(`${API_URL}/v1/research/j1`, () => HttpResponse.json({
    ...job(status), processing_ms: 0, finished_at: null,
  })));
  openJob();
  await screen.findByRole("button", { name: "Cancel job" });
  expect(screen.queryByText(/Worker time/)).toBeNull();
});
