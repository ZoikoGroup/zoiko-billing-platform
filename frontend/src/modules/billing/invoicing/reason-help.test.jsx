import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ReasonMismatch, ReasonTemplates, reasonAmountMismatch, reasonTemplates } from "./reason-help";

it("250: templates per country name the invoice, are long enough, and are only a start the person edits", () => {
  const onPick = vi.fn();
  render(<ReasonTemplates country="AU" number="AU1-INV-000001" value="" onPick={onPick} />);
  expect(screen.getByText(/brief explanation for the adjustment note/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /higher than agreed/ }));
  expect(onPick).toHaveBeenCalledWith("The price on AU1-INV-000001 was higher than agreed: ");
  for (const c of ["AU", "GB", "NZ"]) for (const debit of [false, true]) {
    for (const t of reasonTemplates(c, "INV-1", debit)) { expect(t.trim().split(/\s+/).length).toBeGreaterThan(2); expect(t.length).toBeGreaterThan(10); }
  }
});

it.each([
  ["Partial refund for May", true, true], ["Part of the work was not done", true, true], ["The whole order was cancelled", false, true],
  ["Partial refund for May", false, false], ["The order was cancelled", true, false], ["Full refund of a part", true, false], ["Department closed", true, false],
])("259: %s with full=%s warns: %s", (reason, full, warns) => {
  expect(Boolean(reasonAmountMismatch(reason, full))).toBe(warns);
  const { queryByTestId } = render(<ReasonMismatch reason={reason} full={full} />);
  expect(Boolean(queryByTestId("reason-mismatch"))).toBe(warns);
});
