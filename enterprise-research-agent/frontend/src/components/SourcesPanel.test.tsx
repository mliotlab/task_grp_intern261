import { render, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API_URL, auth, type Citation } from "../api/client";
import { DEMO_USER, mockTokenFor } from "../mocks/handlers";
import { server } from "../mocks/server";
import { SourcesPanel } from "./SourcesPanel";

it("normalizes PDF line endings and excessive blank lines while keeping paragraphs", async () => {
  auth.token = mockTokenFor(DEMO_USER.email);
  const citation: Citation = {
    marker: "[1]", document_id: "d1", chunk_id: "c1", filename: "policy.pdf", page: 2,
  };
  server.use(http.get(`${API_URL}/v1/chunks/c1`, () => HttpResponse.json({
    id: "c1", document_id: "d1", filename: "policy.pdf", page: 2,
    text: "\r\n  First paragraph.\r\n\r\n \r\n\r\nSecond paragraph.\r\n",
  })));
  const { container } = render(
    <SourcesPanel citations={[citation]} selected={citation} onSelect={vi.fn()} />,
  );
  await waitFor(() => expect(container.querySelector("blockquote")).toHaveTextContent("Second paragraph."));
  expect(container.querySelector("blockquote")?.textContent).toBe("First paragraph.\n\nSecond paragraph.");
});
