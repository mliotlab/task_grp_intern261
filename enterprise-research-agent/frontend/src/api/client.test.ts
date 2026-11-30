import { http, HttpResponse } from "msw";

import { server } from "../mocks/server";
import { api, API_URL, ApiError, auth } from "./client";

describe("api client", () => {
  it("parses the unified error format", async () => {
    server.use(
      http.get(`${API_URL}/v1/collections`, () =>
        HttpResponse.json(
          { error: { code: "not_found", message: "Collection not found", request_id: "abc123" } },
          { status: 404 },
        ),
      ),
    );

    const err = await api("/v1/collections").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({
      status: 404,
      code: "not_found",
      message: "Collection not found",
      requestId: "abc123",
    });
  });

  it("falls back to the status text when the body is not the error format", async () => {
    server.use(
      http.get(`${API_URL}/v1/collections`, () =>
        HttpResponse.text("Bad Gateway", { status: 502, statusText: "Bad Gateway" }),
      ),
    );

    await expect(api("/v1/collections")).rejects.toMatchObject({
      status: 502,
      code: "http_error",
      message: "Bad Gateway",
    });
  });

  it("reports a network failure as an ApiError", async () => {
    server.use(http.get(`${API_URL}/v1/collections`, () => HttpResponse.error()));

    await expect(api("/v1/collections")).rejects.toMatchObject({ status: 0, code: "network_error" });
  });

  it("sends the bearer token and clears it on 401", async () => {
    let seenAuthHeader: string | null = null;
    server.use(
      http.get(`${API_URL}/v1/collections`, ({ request }) => {
        seenAuthHeader = request.headers.get("Authorization");
        return HttpResponse.json(
          { error: { code: "unauthorized", message: "Token expired", request_id: "r1" } },
          { status: 401 },
        );
      }),
    );
    auth.token = "some-token";

    await expect(api("/v1/collections")).rejects.toMatchObject({ status: 401 });
    expect(seenAuthHeader).toBe("Bearer some-token");
    expect(auth.token).toBeNull();
  });
});
