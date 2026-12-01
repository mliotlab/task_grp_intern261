import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";

import App from "../App";
import { API_URL, auth } from "../api/client";
import { collectionsApi, type DocumentItem } from "../api/collections";
import { DEMO_USER, mockTokenFor } from "../mocks/handlers";
import { server } from "../mocks/server";

function renderSignedIn(path = "/collections") {
  auth.token = mockTokenFor(DEMO_USER.email);
  return render(
    <MemoryRouter
      initialEntries={[path]}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <App />
    </MemoryRouter>,
  );
}

async function createCollection(name: string) {
  fireEvent.click(await screen.findByRole("button", { name: "New collection" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: name } });
  fireEvent.click(screen.getByRole("button", { name: "Create collection" }));
  await screen.findByRole("heading", { name, level: 2 });
}

function upload(...files: File[]) {
  fireEvent.change(screen.getByLabelText("Upload documents"), { target: { files } });
}

const pdf = (name: string, bytes = 2048) =>
  new File([new Uint8Array(bytes)], name, { type: "application/pdf" });

async function seedCollection() {
  auth.token = mockTokenFor(DEMO_USER.email);
  return collectionsApi.create({ name: "Reports" });
}

function document(collectionId: string, index = 0): DocumentItem {
  return {
    id: `document-${index}`,
    collection_id: collectionId,
    filename: `report-${index}.pdf`,
    size_bytes: 2048,
    status: "processing",
    error: null,
    created_at: "2026-12-01T08:00:00Z",
  };
}

describe("collections and document upload (FR-02, FR-06)", () => {
  it("shows an empty state, then creates and opens a collection", async () => {
    renderSignedIn();
    expect(await screen.findByText("No collections yet")).toBeInTheDocument();

    await createCollection("Security policies");

    const sidebar = screen.getByRole("complementary", { name: "Your collections" });
    expect(within(sidebar).getByRole("link", { name: /Security policies/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("uploads a document and follows its status until it is ready", async () => {
    renderSignedIn();
    await createCollection("Reports");

    upload(pdf("annual-report.pdf"));

    const row = (await screen.findByText("annual-report.pdf")).closest("tr")!;
    expect(row).toHaveTextContent("2.0 KB");
    expect(await within(row).findByText("Ready", {}, { timeout: 2000 })).toBeInTheDocument();
  });

  it("shows why a document failed to process", async () => {
    renderSignedIn();
    await createCollection("Reports");

    upload(pdf("scan-will-fail.pdf"));

    const row = (await screen.findByText("scan-will-fail.pdf")).closest("tr")!;
    expect(await within(row).findByText("Failed", {}, { timeout: 2000 })).toBeInTheDocument();
    expect(row).toHaveTextContent("No extractable text found in the document.");
    expect(row).not.toHaveTextContent("ValueError");
  });

  it("rejects unsupported and oversized files before uploading", async () => {
    renderSignedIn();
    await createCollection("Reports");

    const notes = new File(["hello"], "notes.txt", { type: "text/plain" });
    const huge = pdf("huge.pdf");
    Object.defineProperty(huge, "size", { value: 21 * 1024 * 1024 });
    upload(notes, huge);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("notes.txt: only PDF files are supported.");
    expect(alert).toHaveTextContent("huge.pdf: files must be 20 MB or smaller.");
    expect(screen.getByText("No documents yet. Upload a few files to start.")).toBeInTheDocument();
  });

  it("does not create a duplicate when the same file is uploaded twice", async () => {
    renderSignedIn();
    await createCollection("Reports");

    upload(pdf("policy.pdf"));
    await screen.findByText("Ready");
    await waitFor(() => expect(screen.getByLabelText("Upload documents")).toBeEnabled());
    upload(pdf("policy.pdf"));

    expect(await screen.findByRole("status")).toHaveTextContent("already in this collection");
    expect(screen.getAllByText("policy.pdf")).toHaveLength(1);
  });

  it("explains that uploading a failed document again does not retry it", async () => {
    renderSignedIn();
    await createCollection("Reports");
    upload(pdf("scan-fail.pdf"));
    await screen.findByText("Failed");
    await waitFor(() => expect(screen.getByLabelText("Upload documents")).toBeEnabled());

    upload(pdf("scan-fail.pdf"));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "already in this collection (status: failed). Uploading it again does not retry processing.",
    );
    expect(screen.getAllByText("scan-fail.pdf")).toHaveLength(1);
  });

  it("deduplicates a renamed file by its contents, matching backend SHA-256", async () => {
    renderSignedIn();
    await createCollection("Reports");
    upload(pdf("original.pdf"));
    await screen.findByText("Ready");
    await waitFor(() => expect(screen.getByLabelText("Upload documents")).toBeEnabled());

    upload(pdf("renamed.pdf"));

    expect(await screen.findByRole("status")).toHaveTextContent("renamed.pdf: already in this collection");
    expect(screen.getAllByText("original.pdf")).toHaveLength(1);
    expect(screen.queryByText("renamed.pdf")).toBeNull();
  });

  it.each(["", "application/octet-stream"])(
    "uploads a PDF when Windows supplies the MIME type %j",
    async (type) => {
      renderSignedIn();
      await createCollection("Reports");

      upload(new File(["%PDF-1.7 test"], "policy.PDF", { type }));

      const row = (await screen.findByText("policy.PDF")).closest("tr")!;
      expect(await within(row).findByText("Ready")).toBeInTheDocument();
      expect(screen.queryByRole("alert")).toBeNull();
    },
  );

  it("shows polling errors and recovers after a temporary server failure", async () => {
    const collection = await seedCollection();
    const item = document(collection.id);
    let calls = 0;
    let recover = false;
    server.use(http.get(`${API_URL}/v1/collections/:collectionId/documents`, () => {
      calls++;
      if (calls > 1 && !recover) {
        return HttpResponse.json({ error: { code: "unavailable", message: "Please try again later." } }, { status: 503 });
      }
      return HttpResponse.json({
        items: [{ ...item, status: recover ? "ready" : "processing" }], total: 1, limit: 100, offset: 0,
      });
    }));
    renderSignedIn(`/collections/${collection.id}`);

    expect(await screen.findByRole("alert")).toHaveTextContent("Please try again later.");
    recover = true;

    expect(await screen.findByText("Ready")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("stops polling when a collection disappears", async () => {
    const collection = await seedCollection();
    let calls = 0;
    server.use(http.get(`${API_URL}/v1/collections/:collectionId/documents`, () => {
      calls++;
      return calls === 1
        ? HttpResponse.json({ items: [document(collection.id)], total: 1, limit: 100, offset: 0 })
        : HttpResponse.json({ error: { code: "not_found", message: "Collection not found" } }, { status: 404 });
    }));
    renderSignedIn(`/collections/${collection.id}`);

    expect(await screen.findByText("Collection not found")).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 120));
    expect(calls).toBe(2);
    expect(screen.queryByLabelText("Upload documents")).toBeNull();
  });

  it("shows Retrying and keeps polling a queued document with a previous error", async () => {
    const collection = await seedCollection();
    let recover = false;
    server.use(http.get(`${API_URL}/v1/collections/:collectionId/documents`, () => HttpResponse.json({
      items: [{ ...document(collection.id), status: recover ? "ready" : "queued", error: recover ? null : "TimeoutError: Service timed out." }],
      total: 1, limit: 100, offset: 0,
    })));
    renderSignedIn(`/collections/${collection.id}`);

    expect(await screen.findByText("Retrying")).toBeInTheDocument();
    expect(screen.getByText(/Service timed out/)).toHaveTextContent("It will be retried automatically.");
    expect(screen.queryByText(/TimeoutError/)).toBeNull();
    recover = true;
    expect(await screen.findByText("Ready")).toBeInTheDocument();
  });

  it("loads documents beyond the first 100 and retains them when polling", async () => {
    const collection = await seedCollection();
    const items = Array.from({ length: 101 }, (_, i) => ({ ...document(collection.id, i), status: "ready" }));
    const offsets: number[] = [];
    server.use(http.get(`${API_URL}/v1/collections/:collectionId/documents`, ({ request }) => {
      const offset = Number(new URL(request.url).searchParams.get("offset"));
      offsets.push(offset);
      return HttpResponse.json({
        items: items.slice(offset, offset + 100).map((item) => ({
          ...item, status: item.id === "document-100" && offsets.filter((value) => value === 100).length === 1 ? "processing" : "ready",
        })), total: items.length, limit: 100, offset,
      });
    }));
    renderSignedIn(`/collections/${collection.id}`);

    fireEvent.click(await screen.findByRole("button", { name: "Load more documents" }));

    const last = (await screen.findByText("report-100.pdf")).closest("tr")!;
    expect(await within(last).findByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("report-0.pdf")).toBeInTheDocument();
    expect(offsets.filter((offset) => offset === 100).length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByRole("button", { name: "Load more documents" })).toBeNull();
  });

  it("opens a collection beyond the first page instead of showing a false 404", async () => {
    const collection = await seedCollection();
    const items = [
      ...Array.from({ length: 100 }, (_, index) => ({ ...collection, id: `collection-${index}`, name: `Collection ${index}` })),
      collection,
    ];
    server.use(http.get(`${API_URL}/v1/collections`, ({ request }) => {
      const offset = Number(new URL(request.url).searchParams.get("offset"));
      return HttpResponse.json({ items: items.slice(offset, offset + 100), total: items.length, limit: 100, offset });
    }));
    renderSignedIn(`/collections/${collection.id}`);

    expect(await screen.findByRole("heading", { name: "Reports", level: 2 })).toBeInTheDocument();
    expect(screen.queryByText("Collection not found")).toBeNull();
  });

  it("shows not found for a collection id the user does not own (FR-07)", async () => {
    auth.token = mockTokenFor(DEMO_USER.email);
    await collectionsApi.create({ name: "Mine" });

    renderSignedIn("/collections/00000000-0000-4000-8000-999999999999");

    expect(await screen.findByText("Collection not found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Mine/ })).toBeInTheDocument();
  });

  it("shows not found for an unknown collection id even with no collections", async () => {
    renderSignedIn("/collections/00000000-0000-4000-8000-999999999999");

    expect(await screen.findByText("Collection not found")).toBeInTheDocument();
    expect(screen.queryByText("No collections yet")).toBeNull();
    expect(screen.getByRole("button", { name: /New collection/ })).toBeInTheDocument();
  });
});
