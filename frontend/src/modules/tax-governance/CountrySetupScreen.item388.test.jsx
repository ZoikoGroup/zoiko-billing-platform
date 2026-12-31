import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

// Item 388: one tax code for many products in step 5 of "Set up a country".
const m = vi.hoisted(() => ({ detail: vi.fn(), products: vi.fn() }));
vi.mock("../../service/reasonHelpService", () => ({ getReasonHelp: vi.fn().mockResolvedValue({}) }));
vi.mock("./governanceService", () => ({
  listSetupCountries: vi.fn().mockResolvedValue({ items: [{ country: "GB", name: "United Kingdom", status: "ready", missing: [] }] }),
  getCountrySetup: (...a) => m.detail(...a), proposeSetupProducts: (...a) => m.products(...a),
  listSetupTaxCodes: vi.fn().mockResolvedValue({ items: [{ tax_code_id: 3, code: "DIG-STD", name: "Digital services" }, { tax_code_id: 4, code: "SVC-STD", name: "Services" }] }),
  recordSetupRegistration: vi.fn(), requestSetupSaleTypes: vi.fn(), confirmSetupCustomers: vi.fn(), createLegalEntity: vi.fn(), updateLegalEntity: vi.fn(),
  setEntityNumbering: vi.fn(), askToOpenSetup: vi.fn(), listLegalEntities: vi.fn().mockResolvedValue({ items: [] }), listPeople: vi.fn().mockResolvedValue({ items: [] }),
}));
vi.mock("./smartHelpService", async (o) => ({ ...(await o()), getKnownTowns: () => Promise.resolve([]) }));
vi.mock("./MigrationPanel", () => ({ default: () => null }));
import { CountrySetupScreen } from "./CountrySetupScreen";

const COUNT = 25;
const plans = (over = () => ({})) => Array.from({ length: COUNT }, (_, i) => ({ product_id: i + 1, name: `Plan ${i + 1}`, code: `P${i + 1}`, currency: "GBP", state: "missing", ...over(i + 1) }));
const data = (items) => ({
  country: "GB", name: "United Kingdom", status: "ready", missing: [], config: { name: "United Kingdom", tax_label: "VAT", number_label: "VAT registration number", checker: "HMRC", currency: "GBP", sale_types: [] },
  companies: [{ id: 7, name: "Mobile Ltd", country_code: "GB" }],
  company: { id: 7, name: "Mobile Ltd", country_code: "GB", missing_fields: [], in_country: true },
  steps: { company: { done: true }, registration: { done: true, record: null }, sale_types: { done: true, items: [] },
    products: { done: false, total: items.length, missing: items.length, items }, customers: { done: true, total: 0, missing: 0, items: [] }, review: { done: false } },
});
const open = async (items = plans()) => {
  m.detail.mockResolvedValue(data(items));
  render(<MemoryRouter initialEntries={["/x?country=GB&entity=7&step=5"]}><CountrySetupScreen user={{ role: "org_admin" }} /></MemoryRouter>);
  const step = await screen.findByTestId("setup-step-5");
  await within(step).findByTestId("bulk-code-bar");
  return within(step);
};
const code = (s, n) => s.getByLabelText(`Tax code for Plan ${n}`).value;
const box = (s, n) => s.getByRole("checkbox", { name: `Select Plan ${n}` });
const pickAll = (s, v) => fireEvent.change(s.getByLabelText("Tax code for all products"), { target: { value: v } });

beforeEach(() => { vi.clearAllMocks(); m.products.mockImplementation((items) => Promise.resolve({ sent: items.length, batch_id: 9, items: items.map((i) => ({ product_id: i.product_id, result: "created" })) })); });

describe("one tax code for many products (item 388)", () => {
  it("sets the code of the ticked products only", async () => {
    const s = await open();
    for (const n of [1, 2, 5]) fireEvent.click(box(s, n));
    expect(s.getByText("3 of 25 selected")).toBeInTheDocument();
    fireEvent.change(s.getByLabelText("Tax code for the selected products"), { target: { value: "3" } });
    fireEvent.click(s.getByRole("button", { name: "Apply to 3 selected" }));
    expect([1, 2, 5].map((n) => code(s, n))).toEqual(["3", "3", "3"]);
    expect([3, 4, 25].map((n) => code(s, n))).toEqual(["", "", ""]);
    expect(s.getByText("DIG-STD is set for 3 products.")).toBeInTheDocument();
    expect(s.getByTestId("code-count")).toHaveTextContent("3 of 25 products have a tax code");
    expect(m.products).not.toHaveBeenCalled();
  });

  it("applying to all keeps the codes chosen by hand, until the person confirms Replace all", async () => {
    const s = await open();
    fireEvent.change(s.getByLabelText("Tax code for Plan 2"), { target: { value: "3" } });
    pickAll(s, "4");
    fireEvent.click(s.getByRole("button", { name: "Apply to all 25" }));
    expect(code(s, 2)).toBe("3");
    expect([1, 3, 25].map((n) => code(s, n))).toEqual(["4", "4", "4"]);
    expect(s.getByText("SVC-STD is set for 24 products. 1 product kept the code chosen before: Plan 2.")).toBeInTheDocument();
    fireEvent.click(s.getByRole("button", { name: "Replace all" }));
    expect(code(s, 2)).toBe("3");                                        // still only a question
    fireEvent.click(s.getByRole("button", { name: "Yes, replace 1" }));
    expect(code(s, 2)).toBe("4");
  });

  it("names what is missing, and sends every product as one request", async () => {
    const s = await open();
    pickAll(s, "4");
    const send = s.getByRole("button", { name: "Send tax codes for approval" });
    expect(send).toBeDisabled();
    expect(s.getByText(/25 products still need a tax code: Plan 1, Plan 2, Plan 3 and 22 more/)).toBeInTheDocument();
    fireEvent.click(s.getByRole("button", { name: "Apply to all 25" }));
    fireEvent.change(s.getByLabelText("Tax code for Plan 9"), { target: { value: "3" } });
    expect(send).toBeEnabled();
    fireEvent.click(send);
    await waitFor(() => expect(m.products).toHaveBeenCalledTimes(1));
    const [items, entity] = m.products.mock.calls[0];
    expect([items.length, items[8].tax_code_id, items[0].tax_code_id, entity]).toEqual([25, 3, 4, "7"]);
    expect(await s.findByText("25 tax codes were sent as one request. Your Finance Approver decides them.")).toBeInTheDocument();
  });

  it("sends only the ticked products, and one that failed keeps its code", async () => {
    m.products.mockResolvedValue({ items: [{ product_id: 1, result: "created" }, { product_id: 2, result: "error", message: "The product was deleted." }] });
    const s = await open();
    pickAll(s, "4");
    fireEvent.click(s.getByRole("button", { name: "Apply to all 25" }));
    fireEvent.click(box(s, 1)); fireEvent.click(box(s, 2));
    fireEvent.click(s.getByRole("button", { name: "Send 2 selected for approval" }));
    await waitFor(() => expect(m.products.mock.calls[0][0].map((i) => i.product_id)).toEqual([1, 2]));
    expect(await s.findByText(/Plan 2: Failed\. The product was deleted\./)).toBeInTheDocument();
    expect(code(s, 2)).toBe("4");
  });

  it("Select all, Shift+click and the Space key", async () => {
    const user = userEvent.setup();
    const s = await open();
    const all = s.getByRole("checkbox", { name: "Select all products" });
    await user.click(all);
    expect(s.getByText("25 of 25 selected")).toBeInTheDocument();
    await user.click(all);
    await user.click(box(s, 3));
    await user.keyboard("{Shift>}"); await user.click(box(s, 7)); await user.keyboard("{/Shift}");
    expect(s.getByText("5 of 25 selected")).toBeInTheDocument();
    expect(all.indeterminate).toBe(true);
    box(s, 20).focus();
    await user.keyboard(" ");
    expect(s.getByText("6 of 25 selected")).toBeInTheDocument();
  });

  it("puts the suggested code in the box when it is the same for all, but the person applies it", async () => {
    const dig = { tax_code_id: 3, code: "DIG-STD", name: "Digital services", why: "the name" };
    const s = await open(plans(() => ({ suggested_code: dig })));
    expect(s.getByLabelText("Tax code for all products")).toHaveValue("3");
    expect(code(s, 1)).toBe("");
    expect(m.products).not.toHaveBeenCalled();
  });

  it("suggests nothing when the products differ in currency", async () => {
    const dig = { tax_code_id: 3, code: "DIG-STD", name: "Digital services", why: "the name" };
    const s = await open(plans((n) => ({ suggested_code: dig, currency: n === 4 ? "USD" : "GBP" })));
    expect(s.getByLabelText("Tax code for all products")).toHaveValue("");
  });
});
