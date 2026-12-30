import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Items 72 and 82: the governed tax code on the product form, the manual fields kept apart, and "Sold by".
const m = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), entities: vi.fn(), codes: vi.fn(), classes: vi.fn(), propose: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ productApi: {
  list: (...a) => m.list(...a), create: (...a) => m.create(...a), listCategories: () => Promise.resolve([]) } }));
vi.mock("./import-wizard", () => ({ default: () => null }));
vi.mock("../../tax-governance/governanceService", () => ({
  listLegalEntities: (...a) => m.entities(...a), listSetupTaxCodes: (...a) => m.codes(...a),
  listClassifications: (...a) => m.classes(...a), proposeClassification: (...a) => m.propose(...a),
}));
import ProductListPage from "./product-list";

const UK = { id: 1, legal_name: "Brightwater UK Ltd", country_code: "GB", tax_regime: "governed", is_default: true, is_active: true };
const IN = { id: 2, legal_name: "Brightwater India Pvt Ltd", country_code: "IN", tax_regime: "legacy_manual", is_active: true };

async function openForm() {
  render(<MemoryRouter><ProductListPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Add Product" }));      // shown once the list has loaded, not when it is asked for
  return screen.findByRole("dialog");
}
const fill = (d) => {
  fireEvent.change(within(d).getByLabelText(/Product Name/), { target: { value: "Team plan" } });
  fireEvent.change(within(d).getByLabelText(/Default Price/), { target: { value: "100" } });
};
const advanced = (d) => fireEvent.click(within(d).getByRole("button", { name: "Show Advanced Fields" }));

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue({ items: [], total: 0 });
  m.create.mockResolvedValue({ id: 55 });
  m.entities.mockResolvedValue({ items: [UK, IN] });
  m.codes.mockResolvedValue({ items: [{ tax_code_id: 3, code: "DIG-STD", name: "Digital services" }] });
  m.classes.mockResolvedValue({ items: [] });
  m.propose.mockResolvedValue({ id: 9 });
});
afterEach(cleanup);

describe("product form: tax code and Sold by", () => {
  it("saves the product, then asks for approval of the chosen code", async () => {
    const d = await openForm();
    fill(d);
    fireEvent.change(await within(d).findByLabelText("Tax code"), { target: { value: "3" } });
    fireEvent.change(within(d).getByLabelText("Sold by"), { target: { value: "1" } });
    fireEvent.click(within(d).getByRole("button", { name: "Create Product" }));
    await waitFor(() => expect(m.propose).toHaveBeenCalledWith(expect.objectContaining({ product_id: 55, tax_code_id: 3 })));
    const body = m.create.mock.calls[0][0];
    expect(body.sold_by_entity_id).toBe(1);
    expect(body).not.toHaveProperty("tax_code_choice");
    expect(await screen.findByTestId("tax-code-notice")).toHaveTextContent("waiting for your Finance Approver");
  });

  it("item 213: names the tax of the company that sells it, and starts in its currency until one is chosen", async () => {
    m.entities.mockResolvedValue({ items: [UK, IN, { id: 3, legal_name: "Brightwater AU Pty Ltd", country_code: "AU", tax_regime: "governed", is_active: true }] });
    const d = await openForm();
    fill(d);
    const code = await within(d).findByLabelText("Tax code");
    const sold = within(d).getByLabelText("Sold by"), currency = within(d).getByLabelText("Preferred Currency");
    expect(code).toHaveAccessibleDescription(/to work out tax\./);
    fireEvent.change(sold, { target: { value: "3" } });
    expect(code).toHaveAccessibleDescription(/to work out GST\./);
    expect(currency).toHaveAttribute("data-value", "AUD");
    fireEvent.change(sold, { target: { value: "1" } });
    expect(code).toHaveAccessibleDescription(/to work out VAT\./);
    expect(currency).toHaveAttribute("data-value", "GBP");
    fireEvent.change(currency, { target: { value: "USD" } });
    fireEvent.change(sold, { target: { value: "3" } });
    expect(currency).toHaveAttribute("data-value", "USD");                                                   // the person's own choice stays
    fireEvent.click(within(d).getByRole("button", { name: "Create Product" }));
    await waitFor(() => expect(m.create).toHaveBeenCalledWith(expect.objectContaining({ currency: "USD", sold_by_entity_id: 3 })));
    expect(m.create.mock.calls[0][0]).not.toHaveProperty("currency_picked");
  });

  it("keeps the product when the code can't be sent, and says so", async () => {
    m.propose.mockRejectedValue(new Error("Not allowed"));
    const d = await openForm();
    fill(d);
    fireEvent.change(await within(d).findByLabelText("Tax code"), { target: { value: "3" } });
    fireEvent.click(within(d).getByRole("button", { name: "Create Product" }));
    expect(await screen.findByTestId("tax-code-notice")).toHaveTextContent(/The product is saved, but its tax code was not sent for approval: Not allowed/);
  });

  it("labels the manual fields when some companies are on manual tax; the group never touches the code", async () => {
    const d = await openForm();
    await within(d).findByLabelText("Tax code");
    advanced(d);
    expect(within(d).getByTestId("manual-tax-heading")).toHaveTextContent("Used only by companies on manual tax");
    fireEvent.change(within(d).getByLabelText("GST / VAT Group"), { target: { value: "EXEMPT" } });
    expect(within(d).getByLabelText("Tax code")).toHaveValue("");
  });

  it("hides them when every company is on governed tax, and hides Sold by with one company", async () => {
    m.entities.mockResolvedValue({ items: [UK] });
    const d = await openForm();
    await within(d).findByLabelText("Tax code");
    advanced(d);
    expect(within(d).queryByLabelText("Tax Rate (%)")).toBeNull();
    expect(within(d).queryByLabelText("GST / VAT Group")).toBeNull();
    expect(within(d).queryByLabelText("Sold by")).toBeNull();
  });

  it("is unchanged for an organization on manual tax with no published codes", async () => {
    m.entities.mockResolvedValue({ items: [IN] });
    m.codes.mockResolvedValue({ items: [] });
    const d = await openForm();
    advanced(d);
    expect(within(d).getByLabelText("Tax Rate (%)")).toBeInTheDocument();
    expect(within(d).queryByLabelText("Tax code")).toBeNull();
    expect(within(d).queryByTestId("manual-tax-heading")).toBeNull();
  });
});
