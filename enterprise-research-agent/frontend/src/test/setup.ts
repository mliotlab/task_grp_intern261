import "@testing-library/jest-dom/vitest";

import { resetMockDb } from "../mocks/handlers";
import { server } from "../mocks/server";

// Every request in a test must hit a mock handler; an unmocked call fails the test.
beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  server.resetHandlers();
  resetMockDb();
  localStorage.clear();
});
afterAll(() => server.close());
