import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { axe } from "../test/a11y";
import { EmptyState, StatCard, StatusPill, StepTrack } from "./billing-ui";

afterEach(cleanup);
const WCAG = { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] }, rules: { "color-contrast": { enabled: false } } };

describe("StatCard", () => {
  it("shows label, value and helper", () => {
    render(<StatCard label="Open exceptions" value={3} helper="Needs fixing" />);
    expect(screen.getByText("Open exceptions")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("Needs fixing")).toBeInTheDocument();
  });
  it("shows a skeleton while loading and never the value", () => {
    render(<StatCard label="Held" value={9} loading />);
    expect(screen.getByRole("status", { name: "Loading Held" })).toBeInTheDocument();
    expect(screen.queryByText("9")).toBeNull();
  });
  it("shows Couldn't load with a working Retry", () => {
    const retry = vi.fn();
    render(<StatCard label="Held" value={9} error="x" onRetry={retry} />);
    fireEvent.click(screen.getByRole("button", { name: /Retry/ }));
    expect(retry).toHaveBeenCalledTimes(1);
  });
});

describe("StepTrack", () => {
  const steps = [
    { n: 1, label: "One", state: "done" }, { n: 2, label: "Two", state: "next", actor: "You" },
    { n: 3, label: "Three", state: "waiting", actor: "Zoiko" }, { n: 4, label: "Four", state: "todo" }, { n: 5, label: "Five", state: "unknown" },
  ];
  it("labels every state in words and marks only the next step current", () => {
    render(<StepTrack steps={steps} label="Setup" />);
    ["Done", "Your turn", "Waiting", "To do", "Couldn't check"].forEach((w) => expect(screen.getByText(w)).toBeInTheDocument());
    expect(screen.getAllByRole("listitem").filter((li) => li.getAttribute("aria-current") === "step")).toHaveLength(1);
  });
  it("has no axe violations in either orientation, with a status pill and an empty state", async () => {
    const { container } = render(<><StepTrack steps={steps} label="Setup" /><StepTrack steps={steps} label="Setup 2" orientation="vertical" /><StatusPill tone="amber">Details missing</StatusPill><EmptyState title="All caught up">Nothing to do.</EmptyState></>);
    expect(await axe(container, WCAG)).toHaveNoViolations();
  });
});
