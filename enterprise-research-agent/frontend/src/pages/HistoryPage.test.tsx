import { fireEvent, render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { MemoryRouter, useNavigate } from "react-router-dom";

import App from "../App";
import { API_URL, auth, type ResearchJob } from "../api/client";
import { researchApi } from "../api/research";
import { DEMO_USER, mockTokenFor } from "../mocks/handlers";
import { server } from "../mocks/server";

const jobs: ResearchJob[] = Array.from({ length: 21 }, (_, i) => ({
  job_id: `job-${i}`, question: `Policy question ${i}`, status: "succeeded", steps: [], citations: [],
  created_at: "2026-12-03T01:00:00Z", updated_at: "2026-12-03T01:00:00Z",
}));

function BackControl() {
  const navigate = useNavigate();
  return <button onClick={() => navigate(-1)}>Browser back</button>;
}

function openHistory(path = "/history") {
  return render(<MemoryRouter initialEntries={[path]}
    future={{ v7_startTransition: true, v7_relativeSplatPath: true }}><App /><BackControl /></MemoryRouter>);
}

beforeEach(() => { auth.token = mockTokenFor(DEMO_USER.email); });

it("paginates server results, searches literally and resets the offset", async () => {
  const calls: URLSearchParams[] = [];
  server.use(http.get(`${API_URL}/v1/research`, ({ request }) => {
    const params = new URL(request.url).searchParams;
    calls.push(params);
    const offset = Number(params.get("offset"));
    const filtered = params.get("q") ? [jobs[0]] : jobs;
    return HttpResponse.json({ items: filtered.slice(offset, offset + 20), total: filtered.length, limit: 20, offset });
  }));
  openHistory();
  expect(await screen.findByRole("link", { name: "Policy question 0" })).toHaveAttribute("href", "/research/job-0");
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  expect(await screen.findByRole("link", { name: "Policy question 20" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Search questions"), { target: { value: " Policy & 100% " } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  await screen.findByRole("link", { name: "Policy question 0" });
  expect(calls.at(-1)?.get("q")).toBe("Policy & 100%");
  expect(calls.at(-1)?.get("offset")).toBe("0");
  expect(screen.queryByRole("navigation", { name: "History pages" })).toBeNull();
});

it("restores search and page when returning from a report", async () => {
  server.use(http.get(`${API_URL}/v1/research`, ({ request }) => {
    const offset = Number(new URL(request.url).searchParams.get("offset"));
    return HttpResponse.json({ items: jobs.slice(offset, offset + 20), total: 21, limit: 20, offset });
  }));
  openHistory("/history?q=Policy&offset=20");
  fireEvent.click(await screen.findByRole("link", { name: "Policy question 20" }));
  await screen.findByText("Report not found");
  fireEvent.click(screen.getByRole("button", { name: "Browser back" }));
  expect(await screen.findByRole("link", { name: "Policy question 20" })).toBeInTheDocument();
  expect(screen.getByLabelText("Search questions")).toHaveValue("Policy");
});

it.each([0, 1])("moves to a valid page when only %i jobs remain", async (total) => {
  const offsets: number[] = [];
  server.use(http.get(`${API_URL}/v1/research`, ({ request }) => {
    const offset = Number(new URL(request.url).searchParams.get("offset"));
    offsets.push(offset);
    return HttpResponse.json({ items: offset || !total ? [] : [jobs[0]], total, limit: 20, offset });
  }));
  openHistory("/history?offset=20");
  if (total) await screen.findByRole("link", { name: "Policy question 0" });
  else await screen.findByText("No research jobs yet.");
  expect(offsets).toEqual([20, 0]);
  expect(screen.queryByRole("navigation", { name: "History pages" })).toBeNull();
});

it("shows empty history and an empty search result", async () => {
  openHistory();
  expect(await screen.findByText("No research jobs yet.")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Search questions"), { target: { value: "missing" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByText("No questions match your search.")).toBeInTheDocument();
});

it("lets the user retry a failed history request", async () => {
  let calls = 0;
  server.use(http.get(`${API_URL}/v1/research`, () => {
    calls++;
    return calls === 1
      ? HttpResponse.json({ error: { code: "unavailable", message: "Please try again." } }, { status: 503 })
      : HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0 });
  }));
  openHistory();
  expect(await screen.findByRole("alert")).toHaveTextContent("Please try again.");
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("No research jobs yet.")).toBeInTheDocument();
});

it("does not expose another account's jobs in the mock history", async () => {
  const { collectionsApi } = await import("../api/collections");
  const collection = await collectionsApi.create({ name: "Private policies" });
  await researchApi.create({ question: "Private account question", collection_id: collection.id });
  const { authApi } = await import("../api/auth");
  await authApi.register({ email: "other@example.com", password: "password123" });
  const token = await authApi.login({ email: "other@example.com", password: "password123" });
  auth.token = token.access_token;
  expect((await researchApi.list()).items).toEqual([]);
});

it("protects history when signed out", async () => {
  auth.token = null;
  openHistory();
  expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
});
