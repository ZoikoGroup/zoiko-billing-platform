import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

// Items 321 to 323: price includes tax on the form, the list and the product page, and automatic tax instead of a typed rate.
const m = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), get: vi.fn(), nextCode: vi.fn(), taxInfo: vi.fn(), bulk: vi.fn(), entities: vi.fn() }));
vi.mock("../../../service/billingService", () => {
  const empty = () => Promise.resolve({ items: [] });
  return {
    productApi: { list: (...a) => m.list(...a), create: (...a) => m.create(...a), get: (...a) => m.get(...a), nextCode: (...a) => m.nextCode(...a),
      taxInfo: (...a) => m.taxInfo(...a), bulkTaxInclusive: (...a) => m.bulk(...a), listCategories: empty },
    pricingApi: { listByProduct: empty }, invoiceApi: { list: empty }, quoteApi: { list: empty }, contractApi: { list: empty },
    subscriptionApi: { list: empty }, auditApi: { list: empty },
  };
});
vi.mock("./import-wizard", () => ({ default: () => null }));
vi.mock("../../tax-governance/governanceService", () => ({
  listLegalEntities: (...a) => m.entities(...a), listSetupTaxCodes: () => Promise.resolve({ items: [] }), listClassifications: () => Promise.resolve({ items: [] }) }));
import ProductListPage from "./product-list";
import ProductProfilePage from "./product-profile";

const UK = { id: 1, legal_name: "Brightwater UK Ltd", country_code: "GB", tax_regime: "legacy_manual", automatic_tax: true, is_default: true, is_active: true };
const IN = { id: 2, legal_name: "Brightwater India Pvt Ltd", country_code: "IN", tax_regime: "legacy_manual", automatic_tax: false, is_active: true };
const PRODUCT = { id: 7, name: "Team plan", code: "P7", product_type: "service", status: "active", is_active: true, currency: "GBP", default_price: "100.00", tax_percentage: "0.000000", tax_inclusive: false };

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue({ items: [PRODUCT, { ...PRODUCT, id: 8, name: "Solo plan", code: "P8" }], total: 2 });
  m.get.mockResolvedValue(PRODUCT);
  m.create.mockResolvedValue({ id: 9 });
  m.nextCode.mockResolvedValue({ next_code: "PROD-1", price_includes_tax_default: true });
  m.entities.mockResolvedValue({ items: [UK, IN] });
  m.bulk.mockResolvedValue({ updated: [7, 8], failed: [] });
});
afterEach(cleanup);

async function openForm() {
  render(<MemoryRouter><ProductListPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Add Product" }));
  const d = await screen.findByRole("dialog");
  fireEvent.change(within(d).getByLabelText(/Product Name/), { target: { value: "New one" } });
  fireEvent.change(within(d).getByLabelText(/Default Price/), { target: { value: "10" } });
  return d;
}

describe("the product form", () => {
  it("322: shows Tax inclusive next to the price, starting from the organization's setting", async () => {
    const d = await openForm();
    const box = within(d).getByRole("checkbox", { name: "Tax inclusive" });             // without opening Advanced
    await waitFor(() => expect(box).toBeChecked());
    expect(box).toHaveAccessibleDescription(/New items include tax/);
    fireEvent.click(within(d).getByRole("button", { name: "Create Product" }));
    await waitFor(() => expect(m.create).toHaveBeenCalled());
    expect(m.create.mock.calls[0][0].tax_inclusive).toBeUndefined();                     // untouched: the server applies the setting
  });

  it("322: sends the person's own choice", async () => {
    const d = await openForm();
    const box = within(d).getByRole("checkbox", { name: "Tax inclusive" });
    await waitFor(() => expect(box).toBeChecked());
    fireEvent.click(box);
    expect(box).not.toBeChecked();
    fireEvent.click(within(d).getByRole("button", { name: "Create Product" }));
    await waitFor(() => expect(m.create).toHaveBeenCalledWith(expect.objectContaining({ tax_inclusive: false })));
  });

  it("323: hides the typed rate when the company that sells it is on automatic tax or asked to move", async () => {
    const d = await openForm();
    fireEvent.click(within(d).getByRole("button", { name: "Show Advanced Fields" }));
    expect(await within(d).findByLabelText("Tax Rate (%)")).toBeInTheDocument();          // no company chosen: the Indian one still types it
    fireEvent.change(within(d).getByLabelText("Sold by"), { target: { value: "1" } });
    expect(within(d).queryByLabelText("Tax Rate (%)")).toBeNull();
    fireEvent.change(within(d).getByLabelText("Sold by"), { target: { value: "2" } });
    expect(within(d).getByLabelText("Tax Rate (%)")).toBeInTheDocument();
  });
});

describe("321: Set price includes tax for the selected products", () => {
  it("asks yes or no, then sends the selection once", async () => {
    render(<MemoryRouter><ProductListPage /></MemoryRouter>);
    await screen.findByText("Team plan");
    fireEvent.click(screen.getAllByRole("checkbox")[0]);
    fireEvent.click(await screen.findByRole("button", { name: "Set price includes tax" }));
    const d = await screen.findByRole("dialog");
    const apply = within(d).getByRole("button", { name: "Set for 2 products" });
    expect(apply).toBeDisabled();
    fireEvent.click(within(d).getByRole("radio", { name: /^Yes/ }));
    fireEvent.click(apply);
    await waitFor(() => expect(m.bulk).toHaveBeenCalledWith([7, 8], true));
    expect(await screen.findByText(/Price includes tax is now Yes for 2 product/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("the product page", () => {
  const open = async (info) => {
    m.taxInfo.mockResolvedValue(info);
    render(<MemoryRouter initialEntries={["/billing/products/7"]}><Routes><Route path="/billing/products/:id" element={<ProductProfilePage />} /></Routes></MemoryRouter>);
    await screen.findByText("Tax & Cost");
  };
  const AUTO = { company: "Brightwater UK Ltd", started: true, text: "Set by automatic tax: DIG-STD → 20% United Kingdom" };

  it("323: says what automatic tax gives instead of 0.000000%", async () => {
    await open({ price_includes_tax_differs: false, automatic_tax: AUTO, manual_rate_used: false });
    expect(await screen.findByText("Set by automatic tax: DIG-STD → 20% United Kingdom")).toBeInTheDocument();
    expect(screen.queryByText("Tax Rate")).toBeNull();
    expect(screen.queryByText(/0\.000000%/)).toBeNull();
    expect(screen.queryByTestId("price-setting-warning")).toBeNull();
  });

  it("323: a company that only asked to move says when it starts; a manual one shows a plain rate", async () => {
    await open({ automatic_tax: { ...AUTO, started: false }, manual_rate_used: true });
    expect(await screen.findByText(/Used from the day Brightwater UK Ltd moves/)).toBeInTheDocument();
    expect(screen.getByText("Tax rate for companies on manual tax")).toBeInTheDocument();
    cleanup();
    await open({ automatic_tax: null, manual_rate_used: true });
    expect(screen.getByText("Tax Rate").nextSibling).toHaveTextContent(/^0%$/);
  });

  it("322: warns when the product differs from the organization's setting", async () => {
    await open({ price_includes_tax_default: true, price_includes_tax_differs: true, automatic_tax: null, manual_rate_used: true });
    expect(await screen.findByTestId("price-setting-warning")).toHaveTextContent(/price does not include tax, but your organization's setting for new items is that prices include tax/);
  });
});
