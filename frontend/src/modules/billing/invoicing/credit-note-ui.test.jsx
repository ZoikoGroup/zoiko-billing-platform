import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const m = vi.hoisted(() => ({ role: "billing_admin", currency: "GBP" }));
vi.mock("../../../api/client", async (orig) => ({ ...(await orig()), getStoredUser: () => ({ role: m.role }) }));
vi.mock("../utils/CurrencyContext", async (orig) => ({ ...(await orig()), getOrgBaseCurrency: () => m.currency }));

import { formatDisplayDate, formatDisplayDateTime } from "../../../utils/billing-helpers";
import { AlreadyCredited, CreditStatusBadge, CreditStepper, InvoiceCreditCell, creditSteps } from "./credit-note-ui";

const show = (el) => render(<MemoryRouter>{el}</MemoryRouter>);
afterEach(() => { cleanup(); m.role = "billing_admin"; m.currency = "GBP"; });
const CN = { created_by_name: "Maya Maker", created_at: "2026-12-29T12:50:00", seller_country: "GB" };
const APPROVED = { ...CN, status: "approved", approved_by_name: "Ravi Kumar", approved_at: "2026-12-29T12:55:00" };
const states = (cn) => creditSteps(cn).map((s) => s.state);

describe("one date format per company (item 136)", () => {
  it("writes the day first everywhere but the United States, with the month as a word", () => {
    expect(formatDisplayDate("2026-12-29", "GB")).toBe("29 Dec 2026");
    expect(formatDisplayDate("2026-12-29", "IN")).toBe("29 Dec 2026");
    expect(formatDisplayDate("2026-12-29", "US")).toBe("Dec 29, 2026");
    expect(formatDisplayDate("", "GB")).toBe("—");
    expect(formatDisplayDateTime("2026-12-29T12:55:00", { country: "GB" })).toMatch(/^\d{1,2} Dec 2026 \d{2}:\d{2}$/);
  });
  it("uses the organization's own currency when the record has no country", () => {
    expect(formatDisplayDate("2026-12-29")).toBe("29 Dec 2026");
    m.currency = "USD";
    expect(formatDisplayDate("2026-12-29")).toBe("Dec 29, 2026");
    m.currency = "";
    expect(formatDisplayDate("2026-12-29")).toBe("Dec 29, 2026");
  });
});

describe("the steps of a credit note (item 139)", () => {
  it.each([
    ["draft", { ...CN, status: "draft" }, ["done", "current", "todo", "todo"]],
    ["rejected", { ...CN, status: "voided", voided_reason: "Rejected by the Finance Approver: wrong line" }, ["done", "stopped", "todo", "todo"]],
    ["approved", APPROVED, ["done", "done", "done", "current"]],
    ["issued, not applied", { ...APPROVED, status: "issued", issued_at: "2026-12-29T13:00:00" }, ["done", "done", "done", "current"]],
    ["issued and applied", { ...APPROVED, status: "fully_applied", issued_at: "2026-12-29T13:00:00" }, ["done", "done", "done", "done"]],
  ])("%s", (_, cn, want) => { expect(states(cn)).toEqual(want); });

  it("says who and when, and marks the current step for a screen reader", () => {
    show(<CreditStepper note={APPROVED} />);
    const steps = within(screen.getByRole("list", { name: "Progress of this credit note" })).getAllByRole("listitem");
    expect(steps[0]).toHaveTextContent(/Created by Maya Maker · \d+ Dec 2026 \d\d:\d\d/);
    expect(steps[2]).toHaveTextContent(/Approved by Ravi Kumar · \d+ Dec 2026 \d\d:\d\d/);
    expect(steps[3]).toHaveAttribute("aria-current", "step");
  });
  it("uses the same words on every chip", () => {
    show(<><CreditStatusBadge note={{ status: "draft" }} /><CreditStatusBadge note={{ status: "issued" }} /><CreditStatusBadge note={{ status: "fully_applied" }} /></>);
    for (const t of ["Awaiting approval", "Issued, not applied", "Issued and applied"]) expect(screen.getByText(t)).toBeInTheDocument();
  });
});

describe("what is already credited (items 133 and 134)", () => {
  const NOTES = [{ id: 9, credit_note_number: "CN/2026/00002", status: "fully_applied", total_amount: "120.00" }];
  it("names and links the credit note, and leaves out voided ones", () => {
    show(<AlreadyCredited currency="GBP" notes={[...NOTES, { id: 10, credit_note_number: "CN/2026/00003", status: "VOIDED", total_amount: "1" }]} />);
    expect(screen.getByRole("listitem")).toHaveTextContent("Already credited by CN/2026/00002 (£120.00) – View");
    expect(screen.getByRole("link", { name: "View CN/2026/00002" })).toHaveAttribute("href", "/billing/credit-notes/9");
  });
  it("links the note in the invoice's row, with the credited and remaining amounts", () => {
    show(<InvoiceCreditCell invoice={{ id: 1, invoice_number: "INV-1", status: "sent", currency: "GBP", credit_notes: NOTES, creditable_amount: "60.00" }} onCreate={() => {}} />);
    expect(screen.getByRole("link", { name: "CN/2026/00002" })).toHaveAttribute("href", "/billing/credit-notes/9");
    expect(screen.getByText("£120.00 credited · £60.00 left")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create credit note for INV-1" })).toBeInTheDocument();
  });
  it("offers no Create to a role the server refuses, and none when nothing is left", () => {
    m.role = "finance_approver";
    const { container } = show(<InvoiceCreditCell invoice={{ id: 1, status: "sent", creditable_amount: "60.00" }} onCreate={() => {}} />);
    expect(container).toBeEmptyDOMElement();
    m.role = "billing_admin";
    show(<InvoiceCreditCell invoice={{ id: 1, status: "paid", currency: "GBP", credit_notes: NOTES, creditable_amount: "0" }} onCreate={() => {}} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
