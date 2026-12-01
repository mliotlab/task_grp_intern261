import { render, screen, within } from "@testing-library/react";

import { StepProgress } from "./StepProgress";

const labels = () =>
  within(screen.getByRole("list", { name: "Research progress" }))
    .getAllByRole("listitem")
    .map((li) => li.querySelector(".step-label")?.textContent);

describe("StepProgress (FR-04)", () => {
  it("shows only the Sprint 2 steps and marks the next one as running", () => {
    render(
      <StepProgress
        jobStatus="running"
        steps={[{ name: "retrieve", status: "done", duration_ms: 95 }]}
      />,
    );
    expect(labels()).toEqual(["Retrieve passages", "Write report", "Verify citations"]);
    const items = screen.getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("completed");
    expect(items[1]).toHaveTextContent("in progress");
  });

  it("marks nothing as running while the job is queued", () => {
    render(<StepProgress jobStatus="queued" steps={[]} />);
    expect(screen.getByRole("list", { name: "Research progress" })).toBeInTheDocument();
    expect(screen.queryByText("in progress")).toBeNull();
  });

  it("labels steps kept from a failed attempt that waits for its retry", () => {
    render(
      <StepProgress
        jobStatus="queued"
        steps={[
          { name: "retrieve", status: "done" },
          { name: "write", status: "failed" },
        ]}
      />,
    );
    const list = screen.getByRole("list", { name: "Previous attempt" });
    expect(list).toHaveClass("steps-previous");
    expect(within(list).getAllByRole("listitem")[1]).toHaveTextContent("failed");
    expect(screen.queryByText("in progress")).toBeNull();
  });

  it("shows plan and extract once the pipeline reports them", () => {
    render(
      <StepProgress
        jobStatus="running"
        steps={[
          { name: "plan", status: "done" },
          { name: "retrieve", status: "done" },
          { name: "extract", status: "done" },
        ]}
      />,
    );
    expect(labels()).toEqual([
      "Plan sub-questions",
      "Retrieve passages",
      "Extract findings",
      "Write report",
      "Verify citations",
    ]);
  });
});
