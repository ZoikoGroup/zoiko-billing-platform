import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";

// BUG-11.4 / 11.13: the right-hand steps of the 7-step row were cut off. Item 363: the row never scrolls either. With room every
// step shows its name; without, the numbers and the name of the current step.

import { Stepper } from "./billing-ui";

const STEPS = ["Customer", "Details", "Line items", "Tax & discounts", "Review", "Preview", "Actions"]
  .map((label, i) => ({ key: i + 1, label }));

afterEach(() => cleanup());

describe("BUG-11 Stepper overflow", () => {
  const atWidth = (width) => vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(width);
  afterEach(() => vi.restoreAllMocks());
  const list = () => screen.getByRole("list", { name: "Wizard progress" });

  it("shows every name when there is room, and never scrolls", () => {
    atWidth(1023);                                      // what a 1440 screen leaves for it
    render(<Stepper steps={STEPS} current={0} />);
    expect(list().className).not.toContain("overflow");
    expect(list()).not.toHaveAttribute("data-compact");
    STEPS.forEach((s) => expect(screen.getByText(s.label).className).not.toContain("sr-only"));
  });

  it("without room keeps the numbers and the name of the current step", () => {
    atWidth(560);
    render(<Stepper steps={STEPS} current={2} />);
    expect(list()).toHaveAttribute("data-compact");
    STEPS.forEach((s, i) => (i === 2 ? expect(screen.getByText(s.label).className).not.toContain("sr-only") : expect(screen.getByText(s.label)).toHaveClass("sr-only")));
    expect(screen.getByRole("button", { name: /Line items/ })).toHaveAttribute("aria-current", "step");
  });

  it("keeps the API: only visited steps are clickable", () => {
    const onSelect = vi.fn();
    render(<Stepper steps={STEPS} current={2} onSelect={onSelect} />);
    const buttons = screen.getAllByRole("button");
    expect(buttons[0]).toBeEnabled();
    expect(buttons[1]).toBeEnabled();
    expect(buttons[2]).toBeDisabled();
    expect(buttons[6]).toBeDisabled();
    fireEvent.click(buttons[0]);
    expect(onSelect).toHaveBeenCalledWith(0);
  });
});
