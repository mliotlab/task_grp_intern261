import { fireEvent, render, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";

import App from "../App";
import { API_URL, auth, type ResearchJob } from "../api/client";
import { collectionsApi } from "../api/collections";
import { DEMO_USER, mockTokenFor } from "../mocks/handlers";
import { server } from "../mocks/server";

// Prepare the real renderer before timing UI assertions; production still lazy-loads it.
import "../components/ReportView";

function renderSignedIn(path = "/research") {
  return render(
    <MemoryRouter
      initialEntries={[path]}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <App />
    </MemoryRouter>,
  );
}

/** A collection with one processed document, created through the (mocked) API. */
async function seedReadyCollection(name = "NIST guidance") {
  const collection = await collectionsApi.create({ name });
  const file = new File([new Uint8Array(4096)], "NIST.SP.800-53r5.pdf", {
    type: "application/pdf",
  });
  await collectionsApi.upload(collection.id, file);
  // The mock moves a document one status step per read: queued → processing → ready.
  await collectionsApi.listDocuments(collection.id);
  await collectionsApi.listDocuments(collection.id);
  return collection;
}

function ask(question: string) {
  fireEvent.change(screen.getByLabelText("Research question"), { target: { value: question } });
  fireEvent.click(screen.getByRole("button", { name: "Start research" }));
}

function job(overrides: Partial<ResearchJob> = {}): ResearchJob {
  return {
    job_id: "j1",
    question: "How should privileged accounts be managed?",
    status: "failed",
    steps: [],
    citations: [],
    report_markdown: null,
    error: null,
    created_at: "2026-12-01T08:00:00Z",
    updated_at: "2026-12-01T08:00:00Z",
    ...overrides,
  };
}

beforeEach(() => {
  auth.token = mockTokenFor(DEMO_USER.email);
});

describe("research question and cited report (FR-03..06)", () => {
  it("asks the user to add documents when there are no collections", async () => {
    renderSignedIn();
    expect(await screen.findByText("Add documents first")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Go to collections/ })).toHaveAttribute(
      "href",
      "/collections",
    );
  });

  it("requires a question of at least 10 characters", async () => {
    await seedReadyCollection();
    renderSignedIn();

    fireEvent.change(await screen.findByLabelText("Research question"), {
      target: { value: "Short" },
    });
    expect(screen.getByRole("button", { name: "Start research" })).toBeDisabled();
    expect(screen.getByText("Add at least 5 more characters.")).toBeInTheDocument();
  });

  it("disables empty collections and selects one that has documents", async () => {
    const ready = await seedReadyCollection();
    await collectionsApi.create({ name: "Empty collection" });
    renderSignedIn();

    expect(await screen.findByRole("option", { name: /Empty collection/ })).toBeDisabled();
    expect(screen.getByLabelText("Collection")).toHaveValue(ready.id);
  });

  it("does not start research when every collection is empty", async () => {
    await collectionsApi.create({ name: "Empty collection" });
    renderSignedIn();

    fireEvent.change(await screen.findByLabelText("Research question"), {
      target: { value: "How should privileged accounts be managed?" },
    });

    expect(screen.getByRole("button", { name: "Start research" })).toBeDisabled();
    expect(screen.getByText(/Upload documents before starting research/)).toBeInTheDocument();
  });

  it("finds research collections beyond the first 100", async () => {
    const ready = await seedReadyCollection();
    const items = [
      ...Array.from({ length: 100 }, (_, index) => ({ ...ready, id: `collection-${index}`, name: `Empty ${index}`, document_count: 0 })),
      { ...ready, document_count: 1 },
    ];
    server.use(http.get(`${API_URL}/v1/collections`, ({ request }) => {
      const offset = Number(new URL(request.url).searchParams.get("offset"));
      return HttpResponse.json({ items: items.slice(offset, offset + 100), total: items.length, limit: 100, offset });
    }));
    renderSignedIn();

    expect(await screen.findByRole("option", { name: /NIST guidance/ })).toBeEnabled();
    expect(screen.getByLabelText("Collection")).toHaveValue(ready.id);
  });

  it("runs a job, shows progress, renders the report and opens a citation", async () => {
    await seedReadyCollection();
    renderSignedIn();
    await screen.findByRole("option", { name: /NIST guidance/ });

    ask("How should privileged accounts be managed?");

    expect(
      await screen.findByRole("heading", { name: "How should privileged accounts be managed?" }),
    ).toBeInTheDocument();
    expect(await screen.findByRole("list", { name: "Research progress" })).toBeInTheDocument();

    // Finished report
    expect(
      await screen.findByRole("heading", { name: "Summary" }, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Completed")).toBeInTheDocument();

    const report = screen.getByRole("article", { name: "Report" });
    const cite = within(report).getAllByRole("button", { name: /^Source 2: NIST.SP.800-53r5.pdf/ })[0];
    fireEvent.click(cite);

    const sources = screen.getByRole("complementary", { name: "Sources" });
    expect(
      await within(sources).findByText(/Employ the principle of least privilege/),
    ).toBeInTheDocument();
    expect(within(sources).getAllByText("Page 21 · AC-6 Least Privilege").length).toBeGreaterThan(0);

    fireEvent.click(within(sources).getByRole("button", { name: "Close source" }));
    expect(within(sources).getByText(/Select a numbered citation/)).toBeInTheDocument();
  });

  it("shows the error when a job fails", async () => {
    await seedReadyCollection();
    renderSignedIn();
    await screen.findByRole("option", { name: /NIST guidance/ });

    ask("Make this research job fail on purpose");

    expect(
      await screen.findByText(/Retrieval failed/, {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });

  it.each(["failed", "queued"] as const)(
    "hides the exception class in a %s job's error",
    async (status) => {
      server.use(http.get(`${API_URL}/v1/research/:jobId`, () =>
        HttpResponse.json(job({ status, error: "RuntimeError: LLM timeout" })),
      ));
      renderSignedIn("/research/j1");

      const message = await screen.findByRole(status === "failed" ? "alert" : "status");
      expect(message).toHaveTextContent("LLM timeout");
      expect(message).not.toHaveTextContent("RuntimeError");
    },
  );

  it("stops polling when a previously running job is no longer accessible", async () => {
    let calls = 0;
    server.use(http.get(`${API_URL}/v1/research/:jobId`, () => {
      calls++;
      return calls === 1
        ? HttpResponse.json(job({ status: "running" }))
        : HttpResponse.json({ error: { code: "not_found", message: "Research job not found" } }, { status: 404 });
    }));
    renderSignedIn("/research/j1");

    expect(await screen.findByText("Report not found")).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 120));
    expect(calls).toBe(2);
  });

  it.each([404, 503])("handles a source preview response with HTTP %s", async (status) => {
    server.use(http.get(`${API_URL}/v1/chunks/:chunkId`, () => HttpResponse.json({
      error: { code: status === 404 ? "not_found" : "unavailable", message: status === 404 ? "Chunk not found" : "Source service unavailable." },
    }, { status })));
    await seedReadyCollection();
    renderSignedIn();
    await screen.findByRole("option", { name: /NIST guidance/ });
    ask("How should privileged accounts be managed?");
    await screen.findByRole("heading", { name: "Summary" }, { timeout: 3000 });
    const report = screen.getByRole("article", { name: "Report" });
    fireEvent.click(within(report).getAllByRole("button", { name: /^Source 2:/ })[0]);
    const sources = screen.getByRole("complementary", { name: "Sources" });

    expect(await within(sources).findByRole("alert")).toHaveTextContent(
      status === 404 ? "This source is no longer available." : "Source service unavailable.",
    );
    expect(within(sources).queryByRole("blockquote")).toBeNull();
    expect(within(sources).getAllByText("Page 21 · AC-6 Least Privilege").length).toBeGreaterThan(0);
    fireEvent.click(within(sources).getByRole("button", { name: "Close source" }));
    expect(within(sources).getByText(/Select a numbered citation/)).toBeInTheDocument();
  });

  it("keeps polling and shows the previous error while a failed attempt waits for its retry", async () => {
    server.use(
      http.get(`${API_URL}/v1/research/:jobId`, () =>
        HttpResponse.json({
          job_id: "j2",
          question: "What changed between the two policies?",
          status: "queued",
          steps: [
            { name: "retrieve", status: "done", duration_ms: 95 },
            { name: "write", status: "failed", duration_ms: 200 },
          ],
          report_markdown: null,
          citations: [],
          error: "The language model did not respond in time.",
          created_at: "2026-11-20T09:15:00Z",
          updated_at: "2026-11-20T09:15:00Z",
        }),
      ),
    );
    renderSignedIn("/research/j2");

    expect(await screen.findByText("Retrying")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "The previous attempt failed: The language model did not respond in time.",
    );
    // Steps of the old attempt are shown as such, and nothing is marked as running.
    expect(screen.getByRole("list", { name: "Previous attempt" })).toBeInTheDocument();
    expect(screen.queryByText("in progress")).toBeNull();
    expect(screen.queryByText("Failed")).toBeNull();
  });

  it("recovers when an attempt fails and the retry succeeds", async () => {
    await seedReadyCollection();
    renderSignedIn();
    await screen.findByRole("option", { name: /NIST guidance/ });

    ask("Please retry this research question");

    expect(
      await screen.findByRole("heading", { name: "Summary" }, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Completed")).toBeInTheDocument();
  });

  it("shows not found for a job that is not the user's (FR-07)", async () => {
    renderSignedIn("/research/00000000-0000-4000-8000-999999999999");
    expect(await screen.findByText("Report not found")).toBeInTheDocument();
  });

  it("does not render HTML or scripts from the report (XSS)", async () => {
    server.use(
      http.get(`${API_URL}/v1/research/:jobId`, () =>
        HttpResponse.json({
          job_id: "j1",
          question: "Is the report sanitised?",
          status: "succeeded",
          steps: [],
          report_markdown:
            'Safe text [1]\n\n<img src=x onerror="alert(1)">\n\n<script>alert(2)</script>\n\n[click](javascript:alert(3))',
          citations: [
            {
              marker: "[1]",
              document_id: "d1",
              chunk_id: "c1",
              filename: "a.pdf",
              page: 1,
              section: null,
            },
          ],
          error: null,
          created_at: "2026-11-20T09:15:00Z",
          updated_at: "2026-11-20T09:15:00Z",
        }),
      ),
    );
    const { container } = renderSignedIn("/research/j1");

    expect(await screen.findByText(/Safe text/)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    const link = screen.queryByRole("link", { name: "click" });
    expect(link?.getAttribute("href") ?? "").not.toMatch(/^javascript:/i);
  });
});
