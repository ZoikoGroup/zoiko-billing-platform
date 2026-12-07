import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Customers page: names from template-instruction rows, the per-row action
// menu (status changes and delete), and the in-app cleanup of rows an older
// import created from the CSV template's "# Field: note" lines.

vi.mock("../../../service/billingService", () => ({
  customerApi: {
    list: vi.fn(), getKPI: vi.fn(() => Promise.resolve(null)), create: vi.fn(), update: vi.fn(),
    activate: vi.fn(() => Promise.resolve({})), deactivate: vi.fn(() => Promise.resolve({})), suspend: vi.fn(() => Promise.resolve({})),
    bulkDelete: vi.fn(), hardDelete: vi.fn(), exportData: vi.fn(),
    templateRows: vi.fn(), cleanupTemplateRows: vi.fn(),
  },
  settingsApi: { getConfig: vi.fn(() => Promise.resolve({ base_currency: "USD" })) },
}));

import { customerApi } from "../../../service/billingService";
import CustomerListPage from "./customer-list";
import { customerName, customerInitials, isTemplateRow, secondaryName } from "./customer-name";

const ACME = { id: 1, customer_code: "CUST-00001", display_name: "Acme", company_name: "Acme Corporation Ltd", email: "billing@acme.com", status: "active", created_at: "2026-11-01" };
const JUNK = { id: 2, customer_code: "BILLINGADDRESSOPTION", display_name: "IN", company_name: "# Billing Country: Optional. e.g. US, IN, CA", status: "active", created_at: "2026-11-01" };

const renderPage = () => render(<MemoryRouter><CustomerListPage /></MemoryRouter>);
const confirmDialog = async () => {
  const dialog = await screen.findByRole("dialog");
  return dialog;
};

beforeEach(() => {
  vi.clearAllMocks();
  customerApi.list.mockResolvedValue({ items: [ACME, JUNK], total: 2 });
  customerApi.templateRows.mockResolvedValue({ found: 0, removable: 0, skipped: 0, rows: [] });
});
afterEach(() => cleanup());

describe("customer names", () => {
  it("never shows a template row by its display name", () => {
    expect(isTemplateRow(JUNK)).toBe(true);
    expect(customerName(JUNK)).toBe("Billing Country: Optional. e.g. US, IN, CA");
    expect(customerInitials(JUNK)).toBe("#");
    expect(secondaryName(JUNK)).toBe("");
  });

  it("uses the display name, then the company, with two-letter initials", () => {
    expect(customerName(ACME)).toBe("Acme");
    expect(secondaryName(ACME)).toBe("Acme Corporation Ltd");
    expect(customerInitials({ display_name: "Globex Industries" })).toBe("GI");
    expect(customerName({ display_name: "  ", company_name: "Initech" })).toBe("Initech");
    expect(customerName({})).toBe("Unnamed");
  });
});

describe("Customers page", () => {
  it("labels template rows instead of listing them as 'IN'", async () => {
    renderPage();
    expect(await screen.findByText("Billing Country: Optional. e.g. US, IN, CA")).toBeInTheDocument();
    expect(screen.queryByText("Template row")).toBeNull();               // no badge
    expect(screen.queryByText("IN", { exact: true })).toBeNull();
  });

  it("leaves out columns that would be empty on this page", async () => {
    customerApi.list.mockResolvedValue({ items: [JUNK, { ...JUNK, id: 3, customer_code: "X" }], total: 2 });
    renderPage();
    await screen.findAllByText("Billing Country: Optional. e.g. US, IN, CA");
    const headers = screen.getAllByRole("columnheader").filter((th) => !th.classList.contains("hidden")).map((th) => th.textContent);
    expect(headers).not.toContain("Contact");                            // no email or phone anywhere
    expect(headers).not.toContain("Company");                            // nothing beyond the name
    expect(headers).toEqual(expect.arrayContaining(["Name", "Status", "Created"]));
  });

  it("keeps a column when any row has a value", async () => {
    renderPage();
    await screen.findByText("Acme");
    const headers = screen.getAllByRole("columnheader").filter((th) => !th.classList.contains("hidden")).map((th) => th.textContent);
    expect(headers).toEqual(expect.arrayContaining(["Contact", "Company"]));
    expect(screen.getByText("Acme Corporation Ltd")).toBeInTheDocument();
  });

  it("deletes one customer from its row menu after confirmation", async () => {
    customerApi.hardDelete.mockResolvedValue({});
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Acme" }));
    fireEvent.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "Delete" }));
    const dialog = await confirmDialog();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(customerApi.hardDelete).toHaveBeenCalledWith(1));
    expect(await screen.findByText("Acme deleted.")).toBeInTheDocument();
  });

  it("explains a refused delete and offers to deactivate instead", async () => {
    customerApi.hardDelete.mockRejectedValue(new Error("Customer has invoices. Deactivate them instead."));
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Acme" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    fireEvent.click(within(await confirmDialog()).getByRole("button", { name: "Delete" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Acme could not be deleted. Customer has invoices.");
    fireEvent.click(within(alert).getByRole("button", { name: "Deactivate instead" }));
    fireEvent.click(within(await confirmDialog()).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(customerApi.deactivate).toHaveBeenCalledWith(1));
  });

  it("only offers status changes that apply", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Acme" }));
    const menu = screen.getByRole("menu");
    expect(within(menu).queryByRole("menuitem", { name: "Activate" })).toBeNull();   // already active
    expect(within(menu).getByRole("menuitem", { name: "Suspend" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
  });

  it("offers to remove import-template rows and refreshes afterwards", async () => {
    customerApi.templateRows.mockResolvedValue({ found: 3, removable: 2, skipped: 1, rows: [] });
    customerApi.cleanupTemplateRows.mockResolvedValue({ found: 3, removable: 2, skipped: 1, applied: true });
    renderPage();
    expect(await screen.findByText(/3 records were created from import-template instruction lines/)).toBeInTheDocument();
    expect(screen.getByText(/1 has billing documents and will be kept/)).toBeInTheDocument();
    customerApi.templateRows.mockResolvedValue({ found: 1, removable: 0, skipped: 1, rows: [] });
    fireEvent.click(screen.getByRole("button", { name: "Remove 2" }));
    fireEvent.click(within(await confirmDialog()).getByRole("button", { name: "Remove 2" }));
    await waitFor(() => expect(customerApi.cleanupTemplateRows).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(/Removed 2 import-template records\. 1 kept/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Remove 2" })).toBeNull());
  });

  it("still removes template rows when the backend has no cleanup endpoint yet", async () => {
    customerApi.templateRows.mockRejectedValue(Object.assign(new Error("Not Found"), { status: 404 }));
    customerApi.hardDelete.mockResolvedValue({});
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Remove all" }));
    customerApi.list.mockResolvedValue({ items: [ACME, JUNK], total: 2 });
    fireEvent.click(within(await confirmDialog()).getByRole("button", { name: "Remove all" }));
    await waitFor(() => expect(customerApi.hardDelete).toHaveBeenCalledWith(2));
    expect(customerApi.hardDelete).not.toHaveBeenCalledWith(1);          // real customers are never touched
    expect(customerApi.list).toHaveBeenCalledWith(expect.objectContaining({ search_term: "#", include_inactive: true }));
    expect(await screen.findByText(/Removed 1 import-template record\./)).toBeInTheDocument();
  });

  it("reports partial bulk failures instead of hiding them", async () => {
    customerApi.suspend.mockImplementation((id) => (id === 2 ? Promise.reject(new Error("Not allowed")) : Promise.resolve({})));
    renderPage();
    await screen.findByText("Acme");
    fireEvent.click(screen.getByRole("checkbox", { name: /Select all/ }));
    fireEvent.click(screen.getByRole("button", { name: "Suspend" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("1 of 2 suspended; 1 failed: Not allowed");
  });

  it("opens the export menu on click", async () => {
    renderPage();
    await screen.findByText("Acme");
    expect(screen.queryByRole("menuitem", { name: /Export CSV/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Export/ }));
    expect(screen.getByRole("menuitem", { name: /Export CSV/ })).toBeInTheDocument();
  });
});
