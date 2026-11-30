import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import App from "../App";
import { auth } from "../api/client";
import { collectionsApi } from "../api/collections";
import { DEMO_USER, mockTokenFor } from "../mocks/handlers";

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
    await screen.findByText("policy.pdf");
    upload(pdf("policy.pdf"));

    await screen.findByText(/1 document/);
    expect(screen.getAllByText("policy.pdf")).toHaveLength(1);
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
