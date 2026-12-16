// BUG-16: Delete on several selected invoices looked dead. The server refused
// the batch (only drafts can be deleted) and the list never showed the error.
import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor, render, fireEvent, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

vi.mock("../../../service/billingService", () => ({
  invoiceApi: { list: vi.fn(), get: vi.fn(), finalize: vi.fn(), sendEmail: vi.fn(), cancel: vi.fn(), bulkDelete: vi.fn() },
}));

import { invoiceApi } from "../../../service/billingService";
import InvoicingPage from "./invoice-list";

const inv = (id, status) => ({
  id, invoice_number: `INV-${id}`, status, issue_date: "2026-11-03", due_date: "2027-12-03",
  total_amount: 100, balance_due: 100, currency: "INR", customer_name: "TCS",
});

async function openAndSelectAll(...invoices) {
  invoiceApi.list.mockResolvedValue({ items: invoices, total: invoices.length });
  render(<MemoryRouter><InvoicingPage /></MemoryRouter>);
  const table = await screen.findByRole("table");
  fireEvent.click(within(table).getAllByRole("checkbox")[0]);
  await screen.findByText(`${invoices.length} selected`);
}
const clickDelete = () => fireEvent.click(screen.getByRole("button", { name: "Delete" }));
const confirmDelete = async () => fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));

beforeEach(() => {
  vi.clearAllMocks();
  invoiceApi.bulkDelete.mockResolvedValue({});
});

describe("Invoice list bulk delete (BUG-16)", () => {
  it("asks first, then deletes every selected draft", async () => {
    await openAndSelectAll(inv(1, "draft"), inv(2, "draft"));
    clickDelete();
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Permanently delete INV-1, INV-2?");
    expect(invoiceApi.bulkDelete).not.toHaveBeenCalled();
    await confirmDelete();
    await waitFor(() => expect(invoiceApi.bulkDelete).toHaveBeenCalledWith([1, 2]));
    expect(await screen.findByText("2 invoices deleted.")).toBeInTheDocument();
  });

  it("does nothing when the confirmation is cancelled", async () => {
    await openAndSelectAll(inv(1, "draft"));
    clickDelete();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(invoiceApi.bulkDelete).not.toHaveBeenCalled();
  });

  it("deletes only the drafts of a mixed selection and says what was kept", async () => {
    await openAndSelectAll(inv(1, "draft"), inv(2, "sent"), inv(3, "cancelled"));
    clickDelete();
    expect(await screen.findByRole("dialog")).toHaveTextContent("2 selected invoices are not drafts and will be kept.");
    await confirmDelete();
    await waitFor(() => expect(invoiceApi.bulkDelete).toHaveBeenCalledWith([1]));
    expect(await screen.findByText(/1 invoice deleted. 2 invoices kept because they aren't drafts/)).toBeInTheDocument();
  });

  it("explains why nothing can be deleted when no draft is selected", async () => {
    await openAndSelectAll(inv(1, "sent"), inv(2, "cancelled"), inv(3, "cancelled"));
    clickDelete();
    expect(await screen.findByText(/These 3 invoices can't be deleted. Only drafts can be deleted/)).toBeInTheDocument();
    expect(invoiceApi.bulkDelete).not.toHaveBeenCalled();
  });

  it("shows the server's reason when the delete fails", async () => {
    invoiceApi.bulkDelete.mockRejectedValue(new Error("Nothing was deleted: linked records."));
    await openAndSelectAll(inv(1, "draft"));
    clickDelete();
    await confirmDelete();
    expect(await screen.findByRole("alert")).toHaveTextContent("Nothing was deleted: linked records.");
  });

  it("reports failures of the other bulk actions too", async () => {
    invoiceApi.cancel.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error("Invoice is already cancelled."));
    await openAndSelectAll(inv(1, "sent"), inv(2, "cancelled"));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("1 of 2 invoices cancelled; 1 failed: Invoice is already cancelled.");
  });
});
