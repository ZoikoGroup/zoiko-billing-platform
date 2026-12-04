import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Recent Customers: genuine customer records from the customer API (never
// schema text), with search, sorting, pagination and navigation.

const m = vi.hoisted(() => ({ list: vi.fn(), navigate: vi.fn() }));
vi.mock("../../service/billingService", () => ({ customerApi: { list: (...a) => m.list(...a) } }));
vi.mock("react-router-dom", async (orig) => ({ ...(await orig()), useNavigate: () => m.navigate }));

import RecentCustomersTable from "./RecentCustomersTable";

const ROW = (id, over = {}) => ({ id, company_name: `Acme ${id}`, display_name: `Acme ${id}`, email: `a${id}@acme.test`,
  customer_type: "business", billing_country: "United Kingdom", created_at: "2026-11-30T09:00:00Z", status: "active", ...over });

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue({ items: [ROW(1), ROW(2, { customer_type: "non_profit", email: null })], total: 2 });
});
afterEach(() => cleanup());

const show = async (props = {}) => { render(<MemoryRouter><RecentCustomersTable totalCustomers={2} {...props} /></MemoryRouter>); await screen.findByTestId("customer-row-1"); };

describe("RecentCustomersTable", () => {
  it("shows name, company, email, type, country, created date and status for each customer", async () => {
    await show();
    const row = screen.getByTestId("customer-row-1");
    for (const t of ["Acme 1", "a1@acme.test", "business", "United Kingdom", "2026-11-30", "active"]) {
      expect(within(row).getAllByText(t).length).toBeGreaterThan(0);
    }
    expect(within(screen.getByTestId("customer-row-2")).getByText("non profit")).toBeInTheDocument();
    expect(within(screen.getByTestId("customer-row-2")).getAllByText("—").length).toBeGreaterThan(0);   // missing email -> dash
  });

  it("starts newest first, active customers only, a 5-row preview", async () => {
    await show();
    expect(m.list).toHaveBeenCalledWith(expect.objectContaining({ page: 1, per_page: 5, sort_by: "created_at", sort_order: "desc", include_inactive: false }));
    expect(screen.queryByRole("button", { name: /view more/i })).not.toBeInTheDocument();
  });

  it("searches (debounced) and asks the server, resetting to page 1", async () => {
    await show();
    fireEvent.change(screen.getByLabelText("Search customers"), { target: { value: "acme" } });
    await waitFor(() => expect(m.list).toHaveBeenLastCalledWith(expect.objectContaining({ search_term: "acme", page: 1 })));
  });

  it("sorts by a column and flips direction on a second click", async () => {
    await show();
    fireEvent.click(screen.getByRole("button", { name: /^Email/i }));
    await waitFor(() => expect(m.list).toHaveBeenLastCalledWith(expect.objectContaining({ sort_by: "email", sort_order: "asc" })));
    fireEvent.click(screen.getByRole("button", { name: /^Email/i }));
    await waitFor(() => expect(m.list).toHaveBeenLastCalledWith(expect.objectContaining({ sort_by: "email", sort_order: "desc" })));
    expect(screen.getByRole("columnheader", { name: /Email/ })).toHaveAttribute("aria-sort", "descending");
  });

  it("View more expands to 10 per page and paginates; Show less collapses", async () => {
    m.list.mockResolvedValue({ items: [ROW(1)], total: 25 });
    await show({ totalCustomers: 25 });
    expect(screen.queryByTestId("customers-page-info")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /view more/i }));
    await waitFor(() => expect(m.list).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, per_page: 10 })));
    expect(screen.getByTestId("customers-page-info")).toHaveTextContent("Page 1 of 3");
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() => expect(m.list).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2 })));
    expect(screen.getByRole("button", { name: "Previous page" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: /show less/i }));
    await waitFor(() => expect(m.list).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, per_page: 5 })));
  });

  it("opens the customer's own page", async () => {
    await show();
    fireEvent.click(screen.getByRole("button", { name: "View Acme 2" }));
    expect(m.navigate).toHaveBeenCalledWith("/billing/customers/2");
  });

  it("empty org: exact message and an Add Customer action; empty search: a different message", async () => {
    m.list.mockResolvedValue({ items: [], total: 0 });
    render(<MemoryRouter><RecentCustomersTable totalCustomers={0} /></MemoryRouter>);
    expect(await screen.findByText("No customers have been added yet.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /add customer/i }));
    expect(m.navigate).toHaveBeenCalledWith("/billing/customers");
    fireEvent.change(screen.getByLabelText("Search customers"), { target: { value: "zzz" } });
    expect(await screen.findByText("No customers match your search.")).toBeInTheDocument();
  });

  it("shows an error with Retry instead of an empty table", async () => {
    m.list.mockRejectedValueOnce({ detail: "server down" });
    render(<MemoryRouter><RecentCustomersTable totalCustomers={2} /></MemoryRouter>);
    expect(await screen.findByRole("alert")).toHaveTextContent("server down");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByTestId("customer-row-1")).toBeInTheDocument();
  });
});
