import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Smoke tests for the Product List dialogs rebuilt on the shared Modal.

const m = vi.hoisted(() => ({ list: vi.fn(), listCategories: vi.fn(), create: vi.fn(), update: vi.fn(), nextCode: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  productApi: {
    list: (...a) => m.list(...a),
    listCategories: (...a) => m.listCategories(...a),
    create: (...a) => m.create(...a),
    update: (...a) => m.update(...a),
    nextCode: (...a) => m.nextCode(...a),
  },
}));
if (typeof HTMLElement !== "undefined") HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};

import ProductListPage from "./product-list";

const PRODUCT = { id: 3, name: "Widget", code: "W-1", default_price: 10, currency: "USD", status: "active", product_type: "service", billing_frequency: "one_time" };
// Labels have no htmlFor pairing, so reach the input through the label's wrapper.
const fieldIn = (dialog, label) => within(dialog).getByText(label).parentElement.querySelector("input, textarea, select");

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue({ items: [PRODUCT], total: 1 });
  m.listCategories.mockResolvedValue([]);
  m.create.mockResolvedValue({ id: 4 });
  m.update.mockResolvedValue({ id: 3 });
  m.nextCode.mockResolvedValue({ next_code: "PROD-00007", require_sku: false });
});
afterEach(() => cleanup());

async function renderPage() {
  render(<MemoryRouter><ProductListPage /></MemoryRouter>);
  await screen.findByRole("button", { name: "Edit Widget" });
}

describe("Product List dialogs", () => {
  it("New Product: Create is gated on name, calls productApi.create, then closes", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Add Product" }));
    const dialog = await screen.findByRole("dialog", { name: "New Product" });
    const create = within(dialog).getByRole("button", { name: "Create Product" });
    expect(create).toBeDisabled();
    fireEvent.change(fieldIn(dialog, "Product Name *"), { target: { value: "Gizmo" } });
    fireEvent.change(fieldIn(dialog, "SKU / Code"), { target: { value: "GZ-1" } });
    expect(create).toBeEnabled();
    // BUG-47: a price is needed first, and a typed 0 is explained by the field.
    fireEvent.click(create);
    expect(within(dialog).getByText("Price must be greater than 0.")).toBeInTheDocument();
    fireEvent.change(fieldIn(dialog, "Default Price *"), { target: { value: "0" } });
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Price must be greater than 0.");
    expect(m.create).not.toHaveBeenCalled();
    fireEvent.change(fieldIn(dialog, "Default Price *"), { target: { value: "12.5" } });
    fireEvent.click(create);
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create).toHaveBeenCalledWith(expect.objectContaining({ name: "Gizmo", code: "GZ-1", default_price: 12.5 }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("New Product: every visible field is reachable by its label (UX-008)", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Add Product" }));
    const dialog = await screen.findByRole("dialog", { name: "New Product" });
    for (const label of ["Product Name *", "Description (internal, not shown to customers)", "Invoice description (printed on invoices)", "Category", "Brand", "Product Type *", "Status", "Default Price *", "Preferred Currency", "Billing Frequency", "Default Discount (%)"]) {
      expect(within(dialog).getByLabelText(label)).toBeInTheDocument();
    }
  });

  it("New Product: the code field says it auto-generates and previews the next code", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Add Product" }));
    const dialog = await screen.findByRole("dialog", { name: "New Product" });
    await waitFor(() => expect(within(dialog).getByTestId("product-code-hint")).toHaveTextContent("Leave empty to auto-generate (next: PROD-00007)"));
    expect(within(dialog).getByLabelText("SKU / Code")).toHaveAttribute("placeholder", "PROD-00007");
  });

  it("New Product: when Product Settings require a SKU the field is marked required", async () => {
    m.nextCode.mockResolvedValue({ next_code: "PROD-00007", require_sku: true });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Add Product" }));
    const dialog = await screen.findByRole("dialog", { name: "New Product" });
    await waitFor(() => expect(within(dialog).getByTestId("product-code-hint")).toHaveTextContent("A SKU / code is required"));
    expect(within(dialog).getByText("SKU / Code *")).toBeInTheDocument();
  });

  it("Edit Product: Save Changes calls productApi.update with the row id, then closes", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Edit Widget" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Product" });
    expect(fieldIn(dialog, "Product Name *")).toHaveValue("Widget");
    fireEvent.change(fieldIn(dialog, "Product Name *"), { target: { value: "Widget 2" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save Changes" }));
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update).toHaveBeenCalledWith(3, expect.objectContaining({ name: "Widget 2", code: "W-1", default_price: 10 }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("Cancel closes the New Product dialog without calling the API", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Add Product" }));
    const dialog = await screen.findByRole("dialog", { name: "New Product" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(m.create).not.toHaveBeenCalled();
  });

  it("Import opens the import wizard and its Cancel closes it", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    const dialog = await screen.findByRole("dialog", { name: "Import Products & Services" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
