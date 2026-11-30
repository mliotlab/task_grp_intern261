import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import App from "./App";
import { auth } from "./api/client";
import { DEMO_USER } from "./mocks/handlers";

function renderAt(path: string) {
  return render(
    <MemoryRouter
      initialEntries={[path]}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <App />
    </MemoryRouter>,
  );
}

function fillAndSubmit(email: string, password: string, submitLabel: string) {
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: email } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: submitLabel }));
}

describe("authentication (FR-01)", () => {
  it("redirects a signed-out user from a protected page to sign in", () => {
    renderAt("/collections");
    expect(screen.getByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Collections" })).not.toBeInTheDocument();
  });

  it("signs in and returns to the page the user asked for", async () => {
    renderAt("/research");
    fillAndSubmit(DEMO_USER.email, DEMO_USER.password, "Sign in");

    expect(await screen.findByRole("heading", { name: "Research" })).toBeInTheDocument();
    expect(await screen.findByText(DEMO_USER.email)).toBeInTheDocument();
    expect(auth.token).not.toBeNull();
  });

  it("shows an error for a wrong password", async () => {
    renderAt("/login");
    fillAndSubmit(DEMO_USER.email, "wrong-password", "Sign in");

    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password.");
    expect(auth.token).toBeNull();
  });

  it("creates an account and signs the user in", async () => {
    renderAt("/login");
    fireEvent.click(screen.getByRole("tab", { name: "Create account" }));
    fillAndSubmit("new.user@example.com", "S3cure-pass", "Create account");

    expect(await screen.findByRole("heading", { name: "Collections" })).toBeInTheDocument();
    expect(await screen.findByText("new.user@example.com")).toBeInTheDocument();
  });

  it("rejects registering an email that already exists", async () => {
    renderAt("/login");
    fireEvent.click(screen.getByRole("tab", { name: "Create account" }));
    fillAndSubmit(DEMO_USER.email, "another-pass", "Create account");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "An account with this email already exists.",
    );
  });

  it("signs out and goes back to sign in", async () => {
    renderAt("/login");
    fillAndSubmit(DEMO_USER.email, DEMO_USER.password, "Sign in");
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));

    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
    expect(auth.token).toBeNull();
  });

  it("signs out when the stored token is rejected", async () => {
    auth.token = "expired-token";
    renderAt("/collections");

    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
    expect(auth.token).toBeNull();
  });
});
