import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const m = vi.hoisted(() => ({ check: vi.fn(), confirm: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ governedTaxApi: { checkTaxPoint: (...a) => m.check(...a), confirmTaxPoint: (...a) => m.confirm(...a) } }));

import TaxPointSuggestion from "./tax-point-suggestion";

const BASIS = "a".repeat(64);
const slice = { line_number: 1, kind: "INVOICE", payment_id: null, tax_point: "2026-12-31", rate: "20", gross: "19.79", net: "16.49", vat: "3.30", reason: "Nothing was paid before the invoice." };
const ready = { state: "suggested", tax_date: "2026-12-31", can_confirm: true, basis: BASIS, slices: [slice], reasons: [], payments: [], answers: [], lines: [{ line_id: 5, line_number: 1, description: "Plan" }] };
const unlinked = { ...ready, state: "held", tax_date: null, can_confirm: false, basis: null, slices: [], reasons: [{ code: "PAYMENT_NOT_LINKED", message: "Payment PAY-1 isn't linked to a line yet." }],
  payments: [{ payment_id: 9, number: "PAY-1", received: "2026-12-20", free: "6.00", currency: "GBP" }] };

beforeEach(() => { vi.clearAllMocks(); m.confirm.mockResolvedValue({}); });
afterEach(() => cleanup());

describe("Suggested UK tax date", () => {
  it("shows the parts with their reasons and saves only when a person confirms", async () => {
    const done = vi.fn();
    render(<TaxPointSuggestion invoiceId={7} point={ready} onConfirmed={done} />);
    expect(screen.getByText(/still waiting for Tax approval/)).toBeInTheDocument();
    expect(screen.getByText("Nothing was paid before the invoice.")).toBeInTheDocument();
    expect(m.confirm).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /^Confirm .* as the tax date$/ }));
    await waitFor(() => expect(m.confirm).toHaveBeenCalledWith(7, BASIS, []));
    await waitFor(() => expect(done).toHaveBeenCalled());
  });

  it("asks about every earlier payment, and the new answer must be checked before it can be confirmed", async () => {
    m.check.mockResolvedValue({ tax_point: { ...ready, payments: unlinked.payments } });
    render(<TaxPointSuggestion invoiceId={7} point={unlinked} />);
    expect(screen.getByText("No date can be suggested yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /as the tax date/ })).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: "Yes" }));
    expect(screen.getByRole("button", { name: "Check the dates" })).toBeDisabled();          // no amount yet
    fireEvent.change(screen.getByLabelText(/Amount/), { target: { value: "6.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Check the dates" }));
    await waitFor(() => expect(m.check).toHaveBeenCalledWith(7, [{ payment_id: 9, line_id: 5, amount: "6.00" }]));
    fireEvent.click(await screen.findByRole("button", { name: /as the tax date/ }));
    await waitFor(() => expect(m.confirm).toHaveBeenCalledWith(7, BASIS, [{ payment_id: 9, line_id: 5, amount: "6.00" }]));
  });

  it("'No' is an answer too, and a refusal is shown", async () => {
    m.check.mockRejectedValue(new Error("The invoice changed."));
    render(<TaxPointSuggestion invoiceId={7} point={unlinked} />);
    fireEvent.click(screen.getByRole("radio", { name: "No" }));
    fireEvent.click(screen.getByRole("button", { name: "Check the dates" }));
    await waitFor(() => expect(m.check).toHaveBeenCalledWith(7, [{ payment_id: 9, line_id: null, amount: "0" }]));
    expect(await screen.findByRole("alert")).toHaveTextContent("The invoice changed.");
  });

  it("a confirmed date shows its parts and has nothing to press", () => {
    render(<TaxPointSuggestion invoiceId={7} point={{ state: "confirmed", tax_date: "2026-12-31", slices: [slice] }} />);
    expect(screen.getByTestId("tax-point-confirmed")).toHaveTextContent("Confirmed tax date");
    expect(screen.queryByRole("button")).toBeNull();
  });
});
