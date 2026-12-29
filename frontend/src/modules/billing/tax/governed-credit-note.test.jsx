import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { axe } from "../../../test/a11y";
import { formatDisplayCurrency } from "../../../utils/billing-helpers";

// ZB-TAX-ARCH-001 Phase 5d PR 1: the governed credit-note screen (pilot step 3.4).

const m = vi.hoisted(() => ({
  user: { id: 2, role: "billing_admin" },
  summary: vi.fn(), creditable: vi.fn(), previewCredit: vi.fn(), createCredit: vi.fn(),
}));
vi.mock("../../../api/client", async (orig) => ({ ...(await orig()), getStoredUser: () => m.user }));
vi.mock("../../../service/billingService", () => ({
  governedTaxApi: {
    invoiceSummary: (...a) => m.summary(...a), exceptions: vi.fn(), requestQuote: vi.fn(),
    creditable: (...a) => m.creditable(...a), previewCredit: (...a) => m.previewCredit(...a),
    createCredit: (...a) => m.createCredit(...a),
  },
}));

import GovernedTaxPanel from "./governed-tax-panel";
import GovernedCreditNoteModal, { fractionFor } from "./governed-credit-note";

const SENT = {
  invoice_id: 11, governed: true, status: "SENT", currency: "GBP", freshness: { status: "COMMITTED" },
  engine_label: "Zoiko rule pack GB-VAT-DOMESTIC-SERVICES v1",
  totals: { subtotal: "150.00", discount_amount: "0.00", tax_amount: "30.00", total_amount: "180.00" },
  lines: [], warnings: [], blocking_reasons: [], can_issue: false,
};
const LINES = [
  { invoice_item_id: 101, line_number: 1, description: "Consulting", quantity: "3", net: "100.00", tax_amount: "20.00",
    credited_fraction: "0", remaining_fraction: "1.0000000000", outcome: "STANDARD", legal_reason: "domestic standard-rated service",
    components: [{ component_code: "GB-VAT", label: "UK VAT", rate_percent: "20", tax_amount: "20.00" }] },
  { invoice_item_id: 102, line_number: 2, description: "Support", quantity: "1", net: "50.00", tax_amount: "10.00",
    credited_fraction: "0", remaining_fraction: "1.0000000000", outcome: "STANDARD", legal_reason: "domestic standard-rated service",
    components: [{ component_code: "GB-VAT", label: "UK VAT", rate_percent: "20", tax_amount: "10.00" }] },
];
const CREDITABLE = { invoice_id: 11, invoice_number: "INV-11", customer_name: "Acme Ltd", total_amount: "180.00", status: "SENT", currency: "GBP", provider_committed: false,
  lines: LINES, credit_notes: [] };
const PREVIEW_FULL = { invoice_id: 11, currency: "GBP", provider_committed: false, subtotal: "150.00", tax_amount: "30.00",
  total_amount: "180.00", lines: [
    { invoice_item_id: 101, line_number: 1, description: "Consulting", credited_net: "100.00", outcome: "STANDARD",
      legal_reason: "domestic standard-rated service", components: [{ component_code: "GB-VAT", label: "UK VAT", rate_percent: "20", credited_tax: "20.00" }] },
    { invoice_item_id: 102, line_number: 2, description: "Support", credited_net: "50.00", outcome: "STANDARD",
      legal_reason: "domestic standard-rated service", components: [{ component_code: "GB-VAT", label: "UK VAT", rate_percent: "20", credited_tax: "10.00" }] },
  ] };

const renderPanel = () => render(<MemoryRouter><GovernedTaxPanel invoiceId={11} currency="GBP" /></MemoryRouter>);
const TAX_LINE = "VAT is reversed from INV-11 at the original 20%.";
async function openModal() {
  render(<MemoryRouter><GovernedCreditNoteModal open invoiceId={11} taxLine={TAX_LINE} onClose={() => {}} /></MemoryRouter>);
  const dialog = await screen.findByRole("dialog", { name: /Create credit note/ });
  expect(within(dialog).getByText(TAX_LINE)).toBeInTheDocument();
  await within(dialog).findByLabelText(/Full credit/);
  return dialog;
}

beforeEach(() => {
  m.user = { id: 2, role: "billing_admin" };
  Object.values(m).forEach((f) => typeof f === "function" && f.mockReset?.());
  m.summary.mockResolvedValue(SENT);
  m.creditable.mockResolvedValue(CREDITABLE);
  m.previewCredit.mockResolvedValue(PREVIEW_FULL);
});
afterEach(cleanup);

describe("the hint under the reason (DEC-2026-12-29-AU-ADJUSTMENT-REASON)", () => {
  const AU_HINT = /This will be printed on the adjustment note as the explanation\./;
  it("tells an Australian company that the reason is printed, unless it types a note to the customer", async () => {
    render(<MemoryRouter><GovernedCreditNoteModal open invoiceId={11} reasonPrinted onClose={() => {}} /></MemoryRouter>);
    const reason = await screen.findByLabelText("Reason (required)");
    expect(reason).toHaveAccessibleDescription(AU_HINT);
    expect(screen.queryByText(/the customer never does/)).toBeNull();
    fireEvent.change(screen.getByLabelText(/Note to customer/), { target: { value: "One seat removed" } });
    expect(reason).toHaveAccessibleDescription(/note to customer is printed on the adjustment note instead/);
    expect(screen.queryByText(AU_HINT)).toBeNull();
  });
  it("keeps the reason internal for a UK company", async () => {
    const dialog = await openModal();
    expect(within(dialog).getByLabelText("Reason (internal, required)")).toHaveAccessibleDescription(/the customer never does/);
    expect(within(dialog).queryByText(AU_HINT)).toBeNull();
  });
});

describe("the tax section", () => {
  it.each([["billing_admin"], ["auditor"], ["finance_approver"]])("only explains the tax for %s: notes start from one place, the Quick actions", async (role) => {
    m.user = { id: 9, role };
    renderPanel();
    await screen.findByText("Governed tax");
    expect(screen.queryByRole("button", { name: /credit note|debit note/i })).not.toBeInTheDocument();
  });
});

const gbp = (v) => formatDisplayCurrency(v, "GBP");
const FULL = [{ invoice_item_id: 101, fraction: "1.0000000000" }, { invoice_item_id: 102, fraction: "1.0000000000" }];
const review = (dialog) => within(dialog).getByRole("button", { name: "Review credit note" });
const type = (dialog, label, value) => fireEvent.change(within(dialog).getByLabelText(label), { target: { value } });
async function toReview(dialog, reason = "Order cancelled") {
  type(dialog, /Reason/, reason);
  await waitFor(() => expect(review(dialog)).toBeEnabled());
  fireEvent.click(review(dialog));
  return within(await within(dialog).findByTestId("credit-review"));
}

describe("the amounts", () => {
  it("cannot be typed: only lines, quantities, a reason and a note", async () => {
    const dialog = await openModal();
    expect(within(dialog).queryByLabelText(/amount|subtotal|VAT|tax/i)).not.toBeInTheDocument();
    expect(within(dialog).queryAllByRole("spinbutton")).toHaveLength(0);
  });
});

describe("full credit", () => {
  it("shows the invoice, what is left and the server's own totals before anything is typed", async () => {
    const dialog = await openModal();
    expect(within(dialog).getByTestId("credit-invoice")).toHaveTextContent("INV-11 · Acme LtdLeft to credit: £180.00");
    await waitFor(() => expect(m.previewCredit).toHaveBeenCalledWith(11, { lines: FULL }));
    expect(await within(dialog).findByText(gbp("180.00"), { selector: "dd" })).toBeInTheDocument();
    expect(within(dialog).getByText(gbp("30.00"), { selector: "dd" })).toBeInTheDocument();
  });

  it("asks for a reason, reviews in plain words, submits once and says what happens next", async () => {
    let answer;
    m.createCredit.mockReturnValue(new Promise((r) => { answer = r; }));
    const dialog = await openModal();
    const why = "Type a reason of at least 10 characters.";
    expect(await within(dialog).findByText(why)).toBeInTheDocument();
    type(dialog, /Reason/, "too short");
    expect(review(dialog)).toBeDisabled();
    expect(review(dialog)).toHaveAccessibleDescription(why);
    type(dialog, /Note to customer/, " Sorry about that ");
    const seen = await toReview(dialog);
    expect(seen.getByText("£30.00 VAT will be taken back from INV-11 at 20%, exactly as charged.")).toBeInTheDocument();
    expect(seen.getByText("Order cancelled")).toBeInTheDocument();
    expect(seen.getByText("Sorry about that")).toBeInTheDocument();
    const submit = within(dialog).getByRole("button", { name: "Submit for approval" });
    fireEvent.click(submit); fireEvent.click(submit);
    expect(await within(dialog).findByRole("button", { name: "Working…" })).toBeDisabled();
    answer({ credit_note_id: 5, credit_note_number: "CN-5", total_amount: "180.00", tax_amount: "30.00" });
    expect(await within(dialog).findByText(/CN-5 was submitted for approval/)).toBeInTheDocument();
    expect(m.createCredit).toHaveBeenCalledTimes(1);
    expect(m.createCredit).toHaveBeenCalledWith(11, { lines: FULL, reason: "Order cancelled", credit_note_type: "full_credit", customer_note: "Sorry about that" });
    expect(within(dialog).getByText(/Your Finance Approver decides it/)).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Open CN-5" })).toHaveAttribute("href", "/billing/credit-notes/5");
  });

  it("sends no customer note when it is empty", async () => {
    m.createCredit.mockResolvedValue({ credit_note_id: 5, credit_note_number: "CN-5", total_amount: "180.00", tax_amount: "30.00" });
    const dialog = await openModal();
    expect((await toReview(dialog)).getByText("None: nothing is printed")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Submit for approval" }));
    await waitFor(() => expect(m.createCredit).toHaveBeenCalled());
    expect(m.createCredit.mock.calls[0][1]).not.toHaveProperty("customer_note");
  });

  it("says plainly when nothing was created, and lets the person try again", async () => {
    m.createCredit.mockRejectedValue(new Error("This invoice changed. Open it again."));
    const dialog = await openModal();
    await toReview(dialog);
    fireEvent.click(within(dialog).getByRole("button", { name: "Submit for approval" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("This invoice changed. Open it again.");
    expect(within(dialog).getByRole("button", { name: "Submit for approval" })).toBeEnabled();
  });

  it("names and links the credit note when everything is already credited", async () => {
    m.creditable.mockResolvedValue({ ...CREDITABLE, lines: LINES.map((l) => ({ ...l, remaining_fraction: "0.0000000000" })),
      credit_notes: [{ id: 3, credit_note_number: "CN-3", status: "FULLY_APPLIED", total_amount: "180.00" }] });
    render(<MemoryRouter><GovernedCreditNoteModal open invoiceId={11} onClose={() => {}} /></MemoryRouter>);
    expect(await screen.findByText(/nothing left to credit/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View CN-3" })).toHaveAttribute("href", "/billing/credit-notes/3");
    expect(screen.queryByRole("button", { name: "Review credit note" })).not.toBeInTheDocument();
  });

  it("has no axe violations while choosing or reviewing", async () => {
    const dialog = await openModal();
    fireEvent.click(within(dialog).getByLabelText(/Partial credit/));
    expect(await axe(document.body)).toHaveNoViolations();
    fireEvent.click(within(dialog).getByLabelText(/Full credit/));
    await toReview(dialog);
    expect(await axe(document.body)).toHaveNoViolations();
  });
});

describe("partial credit", () => {
  it("credits chosen lines and quantities, with live totals", async () => {
    m.createCredit.mockResolvedValue({ credit_note_id: 6, credit_note_number: "CN-6", total_amount: "40.00", tax_amount: "6.67" });
    const dialog = await openModal();
    fireEvent.click(within(dialog).getByLabelText(/Partial credit/));
    type(dialog, "Quantity to credit for Consulting", "9");
    expect(within(dialog).getByText("Only 3 left to credit.")).toBeInTheDocument();
    expect(review(dialog)).toBeDisabled();
    type(dialog, "Quantity to credit for Consulting", "1");
    await waitFor(() => expect(m.previewCredit).toHaveBeenLastCalledWith(11, { lines: [{ invoice_item_id: 101, fraction: "0.3333333333" }] }));
    await toReview(dialog, "One hour not delivered");
    fireEvent.click(within(dialog).getByRole("button", { name: "Submit for approval" }));
    await waitFor(() => expect(m.createCredit.mock.calls[0][1].credit_note_type).toBe("partial_credit"));
  });

  it("uses the exact remaining fraction when a quantity completes the line", () => {
    const line = { quantity: "3", remaining_fraction: "0.6666666667" };
    expect(fractionFor(line, 2)).toBe("0.6666666667");
    expect(fractionFor(line, 1)).toBe("0.3333333333");
    expect(fractionFor(line, 0)).toBeNull();
    expect(fractionFor({ quantity: "2", remaining_fraction: "1.0000000000" }, 5)).toBe("1.0000000000");
  });
});

describe("provider-committed invoices", () => {
  it("shows the ADJUST progress and links a stuck one to the stuck-transactions screen", async () => {
    m.creditable
      .mockResolvedValueOnce({ ...CREDITABLE, provider_committed: true })
      .mockResolvedValue({ ...CREDITABLE, provider_committed: true,
        credit_notes: [{ id: 7, credit_note_number: "CN-7", total_amount: "180.00",
          adjust: { transaction_id: 70, state: "REVIEW_REQUIRED", last_error: "provider refused" } }] });
    m.createCredit.mockResolvedValue({ credit_note_id: 7, credit_note_number: "CN-7", total_amount: "180.00", tax_amount: "30.00" });
    const dialog = await openModal();
    expect(within(dialog).getByText(/also adjusts the provider transaction/)).toBeInTheDocument();
    await toReview(dialog);
    fireEvent.click(within(dialog).getByRole("button", { name: "Submit for approval" }));
    expect(await within(dialog).findByText("Provider adjustment needs review")).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Open stuck transactions" }))
      .toHaveAttribute("href", "/billing/tax/governance/transactions");
  });

  it("shows earlier credit notes' adjust state while it is in progress", async () => {
    m.creditable.mockResolvedValue({ ...CREDITABLE, provider_committed: true,
      credit_notes: [{ id: 3, credit_note_number: "CN-3", total_amount: "10.00", adjust: { transaction_id: 30, state: "PENDING" } }] });
    const dialog = await openModal();
    expect(within(dialog).getAllByText(/CN-3/).length).toBeGreaterThan(0);
    expect(within(dialog).getByText("Adjusting at the provider…")).toBeInTheDocument();
  });
});
