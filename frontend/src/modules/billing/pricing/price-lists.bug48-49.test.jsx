import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor, within } from "@testing-library/react";

const api = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), update: vi.fn(), activate: vi.fn(), deactivate: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ priceListApi: api }));
vi.mock("../../../service/billingConfigCache", () => ({ subscribeBillingConfigInvalidation: () => () => {}, loadGlobalBillingConfig: () => Promise.resolve({ default_currency: "INR" }) }));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));

import PriceListsPage from "./price-lists";

const item = { id: 1, name: "Maintenance", code: "PR-1", currency: "INR", status: "draft", is_active: true, is_default: false, effective_from: "2026-12-09", effective_to: null };
const page = (items) => ({ items, total: items.length, page: 1, per_page: 20, pages: 1 });

beforeEach(() => { vi.clearAllMocks(); api.list.mockResolvedValue(page([item])); api.create.mockResolvedValue({}); api.activate.mockResolvedValue({}); });
afterEach(() => cleanup());

async function openCreate() {
  render(<PriceListsPage />);
  await screen.findAllByText("Maintenance");
  fireEvent.click(screen.getByRole("button", { name: "Create Price List" }));
  return screen.getByRole("dialog", { name: "Create Price List" });
}

describe("BUG-48 Create Price List form", () => {
  it("uses the standard dialog and fields", async () => {
    const dialog = await openCreate();
    for (const label of [/^Name/, /^Code/, /^Description/, /^Effective From/, /^Effective To/]) {
      expect(within(dialog).getByLabelText(label).className).toContain("border-slate-200");
    }
  });

  it("explains missing fields and sends blanks as null", async () => {
    const dialog = await openCreate();
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(within(dialog).getByText("Name is required.")).toBeInTheDocument();
    expect(within(dialog).getByText("Code is required.")).toBeInTheDocument();
    expect(api.create).not.toHaveBeenCalled();
    fireEvent.change(within(dialog).getByLabelText(/^Name/), { target: { value: "Sh" } });
    fireEvent.change(within(dialog).getByLabelText(/^Code/), { target: { value: "S1" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.create).toHaveBeenCalled());
    expect(api.create.mock.calls[0][0]).toMatchObject({ name: "Sh", code: "S1", effective_to: null, description: null });
    expect(await screen.findByText(/saved as a draft/)).toBeInTheDocument();
  });

  it("keeps the dialog and what was typed when the server refuses", async () => {
    api.create.mockRejectedValue(new Error("Price list with this code already exists"));
    const dialog = await openCreate();
    fireEvent.change(within(dialog).getByLabelText(/^Name/), { target: { value: "Sh" } });
    fireEvent.change(within(dialog).getByLabelText(/^Code/), { target: { value: "S1" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText(/already exists/)).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/^Name/)).toHaveValue("Sh");
  });
});

describe("BUG-49 price list status", () => {
  it("confirms activation and reloads the list", async () => {
    render(<PriceListsPage />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Activate" }))[0]);
    expect(await screen.findByText("Maintenance is now active.")).toBeInTheDocument();
    expect(api.list).toHaveBeenCalledTimes(2);
  });

  it("shows a deactivated list as Inactive", async () => {
    api.list.mockResolvedValue(page([{ ...item, status: "active", is_active: false }]));
    render(<PriceListsPage />);
    await screen.findAllByText("Maintenance");
    expect(screen.getAllByText("Inactive").length).toBeGreaterThan(1); // filter option + badge
  });
});
