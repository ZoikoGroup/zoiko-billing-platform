import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

// Billing History folders: one folder per customer from
// GET /customers/billing-history, opening into that customer's invoices and
// payments; columns with no value on the page are left out.

if (typeof HTMLElement !== "undefined") HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};
const m = vi.hoisted(() => ({ invList: vi.fn(), payList: vi.fn(), history: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  invoiceApi: { list: (...a) => m.invList(...a) },
  paymentApi: { list: (...a) => m.payList(...a) },
  customerApi: { billingHistory: (...a) => m.history(...a) },
  settingsApi: { getConfig: () => Promise.resolve({ base_currency: "USD" }), get: () => Promise.resolve({}) },
}));

import BillingHistoryPage, { nonEmptyColumns, statusLabel } from "./billing-history";

const FOLDERS = {
  reporting_currency: "USD",
  totals: { customers: 2, invoices: 3, payments: 2, billed: 500, collected: 375, outstanding: 200 },
  items: [
    { customer_id: 7, name: "Acme", company_name: "Acme Corporation", customer_code: "ACME", invoice_count: 3, payment_count: 1, billed: 500, collected: 300, outstanding: 200, overdue_count: 1, last_activity: "2026-11-30" },
    { customer_id: 9, name: "Globex", company_name: null, customer_code: "GLOBEX", invoice_count: 0, payment_count: 1, billed: 0, collected: 75, outstanding: 0, overdue_count: 0, last_activity: "2026-11-02" },
  ],
};

function Where() { const l = useLocation(); return <span data-testid="loc">{l.search}</span>; }
const renderAt = (url = "/billing/customers/billing-history") => render(
  <MemoryRouter initialEntries={[url]}>
    <Routes><Route path="/billing/customers/billing-history" element={<><BillingHistoryPage /><Where /></>} /></Routes>
  </MemoryRouter>,
);

beforeEach(() => {
  vi.clearAllMocks();
  m.history.mockResolvedValue(FOLDERS);
  m.invList.mockResolvedValue({ items: [], total: 0 });
  m.payList.mockResolvedValue({ items: [], total: 0 });
});
afterEach(() => cleanup());

describe("Billing history folders", () => {
  it("shows one folder per customer with counts, balances and overdue", async () => {
    renderAt();
    const acme = await screen.findByRole("button", { name: "Open Acme folder" });
    expect(within(acme).getByText("3 invoices")).toBeInTheDocument();
    expect(within(acme).getByText("1 overdue")).toBeInTheDocument();
    expect(within(acme).getByText("Acme Corporation · ACME")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Globex folder" })).toBeInTheDocument();
    expect(screen.getByText((_, el) => el?.tagName === "P" && el.textContent === "2 customer folders")).toBeInTheDocument();
    expect(m.invList).not.toHaveBeenCalled();                 // folders need no transaction list
  });

  it("search narrows folders in the browser", async () => {
    renderAt();
    await screen.findByRole("button", { name: "Open Acme folder" });
    fireEvent.change(screen.getByLabelText("Search billing history"), { target: { value: "glob" } });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open Acme folder" })).toBeNull());
    expect(screen.getByRole("button", { name: "Open Globex folder" })).toBeInTheDocument();
  });

  it("opening a folder lists only that customer's invoices, without a Customer column", async () => {
    m.invList.mockResolvedValue({ items: [{ id: 1, invoice_number: "INV-1", customer_id: 7, customer_name: "Acme", total_amount: 300, balance_due: 200, currency: "USD", status: "partially_paid", issue_date: "2026-11-01", due_date: "2026-11-15" }], total: 1 });
    renderAt();
    fireEvent.click(await screen.findByRole("button", { name: "Open Acme folder" }));
    expect(await screen.findByText("INV-1")).toBeInTheDocument();
    expect(screen.getByTestId("loc").textContent).toBe("?customer=7");
    expect(m.invList).toHaveBeenLastCalledWith(expect.objectContaining({ customer_id: 7 }));
    const headers = screen.getAllByRole("columnheader").map((th) => th.textContent);
    expect(headers).not.toContain("Customer");
    expect(headers).not.toContain("Paid");                    // nothing paid on this page
    expect(headers).toContain("Balance");
    expect(screen.getByText("Partially Paid")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /All customers/ }));
    expect(await screen.findByRole("button", { name: "Open Globex folder" })).toBeInTheDocument();
  });

  it("payments show the customer's name (not 'Customer #9') and hide empty columns", async () => {
    m.payList.mockResolvedValue({ items: [{ id: 5, payment_number: "PAY-5", customer_id: 9, amount: 75, currency: "USD", status: "cleared", payment_type: "manual", payment_date: "2026-11-02" }], total: 1 });
    renderAt("/billing/customers/billing-history?view=all");
    await screen.findByRole("tab", { name: /Payments/ });
    fireEvent.click(screen.getByRole("tab", { name: /Payments/ }));
    expect(await screen.findByText("PAY-5")).toBeInTheDocument();
    expect(await screen.findByText("Globex")).toBeInTheDocument();
    expect(screen.queryByText("Customer #9")).toBeNull();
    const headers = screen.getAllByRole("columnheader").map((th) => th.textContent);
    expect(headers).not.toContain("Reference");               // no transaction ids on this page
    expect(headers).toEqual(expect.arrayContaining(["Receipt", "Customer", "Date", "Type", "Status", "Amount"]));
  });

  it("falls back to all transactions when the backend has no folder endpoint", async () => {
    m.history.mockRejectedValue(Object.assign(new Error("Not Found"), { status: 404 }));
    renderAt();
    expect(await screen.findByText(/Customer folders need the latest API server/)).toBeInTheDocument();
    await waitFor(() => expect(m.invList).toHaveBeenCalled());
  });
});

describe("helpers", () => {
  it("nonEmptyColumns keeps columns without a check and drops empty ones", () => {
    const cols = [{ key: "a" }, { key: "b", hasData: (r) => r.b }, { key: "c", hasData: (r) => r.c }];
    expect(nonEmptyColumns(cols, [{ b: 1 }, {}]).map((c) => c.key)).toEqual(["a", "b"]);
    expect(nonEmptyColumns(cols, []).map((c) => c.key)).toEqual(["a", "b", "c"]);
  });
  it("statusLabel title-cases", () => {
    expect(statusLabel("partially_paid")).toBe("Partially Paid");
    expect(statusLabel("")).toBe("—");
  });
});
