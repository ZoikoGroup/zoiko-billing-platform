import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup, within } from "@testing-library/react";
import { Link, MemoryRouter } from "react-router-dom";

// UK Part D, D3 and D4: the "Set up a country" page. Every action calls the existing endpoints; nothing approves.

const m = vi.hoisted(() => ({
  countries: vi.fn(), detail: vi.fn(), reg: vi.fn(), sale: vi.fn(), codes: vi.fn(), products: vi.fn(), customers: vi.fn(),
  entity: vi.fn(), update: vi.fn(), numbering: vi.fn(), open: vi.fn(), old: vi.fn(),
}));
vi.mock("../../service/reasonHelpService", () => ({ getReasonHelp: vi.fn().mockResolvedValue({ suggestion: "Albion UK Ltd is ready to start automatic VAT in the United Kingdom.", token: "t.s", recent: [] }) }));
vi.mock("./governanceService", () => ({
  listSetupCountries: (...a) => m.countries(...a),
  getCountrySetup: (...a) => m.detail(...a),
  recordSetupRegistration: (...a) => m.reg(...a),
  requestSetupSaleTypes: (...a) => m.sale(...a),
  listSetupTaxCodes: (...a) => m.codes(...a),
  proposeSetupProducts: (...a) => m.products(...a),
  confirmSetupCustomers: (...a) => m.customers(...a),
  createLegalEntity: (...a) => m.entity(...a),
  updateLegalEntity: (...a) => m.update(...a),
  setEntityNumbering: (...a) => m.numbering(...a),
  askToOpenSetup: (...a) => m.open(...a),
  listLegalEntities: vi.fn().mockResolvedValue({ items: [] }),
  listPeople: vi.fn().mockResolvedValue({ items: [] }),
}));
vi.mock("./smartHelpService", async (o) => ({ ...(await o()), getKnownTowns: () => Promise.resolve([]), applyOldCountry: (...a) => m.old(...a) }));
vi.mock("./MigrationPanel", () => ({ default: () => <div data-testid="migration-panel-stub" /> }));

import { CountrySetupScreen } from "./CountrySetupScreen";

const SALE = [
  { key: "B2B_SERVICES", label: "Services to UK businesses" }, { key: "B2C_SERVICES", label: "Services to UK consumers" },
  { key: "B2B_DIGITAL", label: "Digital services (such as software or SaaS) to UK businesses" },
  { key: "B2C_DIGITAL", label: "Digital services (such as software or SaaS) to UK consumers" },
];
const CONFIG = { name: "United Kingdom", tax_label: "VAT", number_label: "VAT registration number", number_hint: "9 digits",
  checker: "HMRC", sale_types: SALE };
const COUNTRIES = { items: [
  { country: "GB", name: "United Kingdom", status: "preparing", missing: ["Zoiko has not opened these sale types yet: Digital."] },
  { country: "AU", name: "Australia", status: "not_available", missing: ["Zoiko does not work out tax for this country yet."] },
] };

function detail({ registration = null, saleStates = {}, migrationEnabled = true, products, customers } = {}) {
  return {
    country: "GB", name: "United Kingdom", status: "preparing", missing: [], config: CONFIG,
    companies: [{ id: 7, name: "Albion UK Ltd", country_code: "GB", tax_regime: "LEGACY_MANUAL" },
                { id: 8, name: "Albion Pty", country_code: "AU", tax_regime: "LEGACY_MANUAL" }],
    company: { id: 7, name: "Albion UK Ltd", country_code: "GB", tax_regime: "LEGACY_MANUAL", missing_fields: [], in_country: true },
    steps: {
      company: { done: true },
      registration: { done: !!registration, record: registration, checked_with: null, checker_on: false },
      sale_types: { done: false, items: SALE.map((s) => ({ ...s, state: saleStates[s.key] || "not_requested", waiting_for: null, reason: null })) },
      products: products || { done: true, total: 1, missing: 0, items: [] },
      customers: customers || { done: true, total: 1, missing: 0, items: [], warning_only: true },
      review: { done: false, migration_enabled: migrationEnabled, migration: null, governed: false },
    },
  };
}

const ADMIN = { role: "org_admin" };
const renderScreen = (user = ADMIN) => render(<MemoryRouter><CountrySetupScreen user={user} /></MemoryRouter>);

async function chooseUk() {
  fireEvent.click(await screen.findByRole("radio", { name: /United Kingdom/ }));
  const select = await screen.findByLabelText("Company");
  fireEvent.change(select, { target: { value: "7" } });
  await waitFor(() => expect(m.detail).toHaveBeenLastCalledWith("GB", "7"));
}

beforeEach(() => {
  vi.clearAllMocks();
  m.countries.mockResolvedValue(COUNTRIES);
  m.detail.mockResolvedValue(detail());
  m.codes.mockResolvedValue({ items: [{ tax_code_id: 3, code: "DIG", name: "Digital services" }] });
});
afterEach(() => cleanup());

describe("Set up a country", () => {
  it("shows each country's status; one that is not available can't be chosen; preparing lists what is missing", async () => {
    renderScreen();
    const au = await screen.findByRole("radio", { name: /Australia/ });
    expect(au).toBeDisabled();
    expect(screen.getByText("Not available yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /United Kingdom/ }));
    expect(await screen.findByText("Zoiko is still preparing this country.")).toBeInTheDocument();
    expect(screen.getByText(/has not opened these sale types yet/)).toBeInTheDocument();
  });

  it("opens on the country and company last worked on, with its progress in the list (item 73)", async () => {
    m.countries.mockResolvedValue({ items: [{ ...COUNTRIES.items[0], progress: { seller_entity_id: 7, company: "Albion UK Ltd", done: 3, total: 7, finished: false } }, COUNTRIES.items[1]],
      resume: { country: "GB", seller_entity_id: 7 } });
    renderScreen();
    await waitFor(() => expect(m.detail).toHaveBeenLastCalledWith("GB", "7"));
    expect(screen.getByRole("radio", { name: /United Kingdom/ })).toBeChecked();
    expect(screen.getByText(/In progress: 3 of 7 steps/)).toBeInTheDocument();
  });

  it("names who a sale type and a product tax code wait for (item 74)", async () => {
    m.detail.mockResolvedValue(detail({ registration: { registration_id: 1, number: "•••••6789", state: "recorded", valid_from: "2026-01-01" },
      products: { done: false, total: 1, missing: 1, items: [{ product_id: 4, name: "Team plan", state: "waiting", proposed: "DIG", waiting_for: "your Finance Approver (Fay Finance)" }] } }));
    renderScreen();
    await chooseUk();
    const step = await screen.findByText(/Waiting for: your Finance Approver \(Fay Finance\)/);
    expect(step).toBeInTheDocument();
  });

  it("lists only companies in that country, with the country name", async () => {
    renderScreen();
    fireEvent.click(await screen.findByRole("radio", { name: /United Kingdom/ }));
    const select = await screen.findByLabelText("Company");
    const names = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(names).toEqual(["Choose a company", "Albion UK Ltd · United Kingdom"]);
  });

  it("saves the VAT number and says it was not checked with HMRC", async () => {
    m.reg.mockResolvedValue({ result: "created", registration_id: 1 });
    renderScreen();
    await chooseUk();
    fireEvent.change(screen.getByLabelText(/VAT registration number/, { selector: "input" }), { target: { value: "GB980780684" } });
    fireEvent.change(screen.getByLabelText(/Effective date of registration \(from the VAT certificate\)/), { target: { value: "2026-01-01" } });
    m.detail.mockResolvedValue(detail({ registration: { registration_id: 1, number: "•••••6789", state: "waiting",
      waiting_for: "your Finance Approver", valid_from: "2026-01-01" } }));
    fireEvent.click(screen.getByRole("button", { name: "Save number" }));
    await waitFor(() => expect(m.reg).toHaveBeenCalledWith("GB", { seller_entity_id: 7, registration_number: "GB980780684", valid_from: "2026-01-01" }));
    expect(await screen.findByText(/Not checked with HMRC/)).toBeInTheDocument();
    expect(screen.getByText(/Waiting for: your Finance Approver/)).toBeInTheDocument();
  });

  it("asks for the chosen sale types only, and shows waiting ones as waiting", async () => {
    m.detail.mockResolvedValue(detail({ registration: { registration_id: 1, number: "•••••6789", state: "recorded", valid_from: "2026-01-01" },
      saleStates: { B2B_SERVICES: "waiting" } }));
    m.sale.mockResolvedValue({ items: [{ sale_type: "B2C_DIGITAL", label: SALE[3].label, result: "created" }] });
    renderScreen();
    await chooseUk();
    const waitingBox = screen.getByRole("checkbox", { name: SALE[0].label });
    expect(waitingBox).toBeDisabled();
    expect(waitingBox).toBeChecked();
    expect(screen.queryByText(/goods to/i)).not.toBeInTheDocument();
    const send = screen.getByRole("button", { name: "Send for approval" });
    expect(send).toBeDisabled();
    // Item 142: it says why, next to the button, on hover and to a screen reader
    const why = "Tick a new sale type to send it for approval.";
    expect(screen.getByText(why)).toBeInTheDocument();
    expect(send).toHaveAccessibleDescription(why);
    expect(send.parentElement).toHaveAttribute("title", why);
    // Item 141: the start date is on the screen once
    expect(screen.getByLabelText("Start date").value).toMatch(/^\d{1,2} [A-Z][a-z]{2} \d{4}$/);
    expect(screen.queryByTestId("date-in-words")).not.toBeInTheDocument();
    expect(screen.getByText("Tax is worked out for invoices with a tax date on or after this date.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: SALE[3].label }));
    expect(screen.queryByText(why)).not.toBeInTheDocument();
    fireEvent.click(send);
    await waitFor(() => expect(m.sale).toHaveBeenCalledWith("GB", expect.objectContaining({ seller_entity_id: 7, sale_types: ["B2C_DIGITAL"] })));
  });

  it("an approved sale type is ticked and locked; one that was rejected can be ticked again", async () => {
    m.detail.mockResolvedValue(detail({ registration: { registration_id: 1, number: "•••••6789", state: "recorded", valid_from: "2026-01-01" },
      saleStates: { B2B_SERVICES: "approved", B2C_SERVICES: "approved", B2B_DIGITAL: "rejected" } }));
    renderScreen();
    await chooseUk();
    for (const s of [SALE[0], SALE[1]]) {
      const box = screen.getByRole("checkbox", { name: s.label });
      expect(box).toBeChecked();
      expect(box).toBeDisabled();
    }
    for (const s of [SALE[2], SALE[3]]) {
      const box = screen.getByRole("checkbox", { name: s.label });
      expect(box).not.toBeChecked();
      expect(box).toBeEnabled();
    }
    expect(screen.getByRole("button", { name: "Send for approval" })).toBeDisabled();       // nothing new was picked
  });

  it("a customer's address is saved only after a person ticks Confirm", async () => {
    m.detail.mockResolvedValue(detail({ customers: { done: false, total: 2, missing: 1, warning_only: true,
      items: [{ customer_id: 31, name: "Acme Ltd", suggested: { country_code: "GB", address_text: "1 Road, Leeds" } }] } }));
    m.customers.mockResolvedValue({ items: [{ customer_id: 31, result: "created", warnings: [] }] });
    renderScreen();
    await chooseUk();
    const save = screen.getByRole("button", { name: /Save confirmed addresses/ });
    expect(save).toBeDisabled();
    expect(m.customers).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("UK region"), { target: { value: "ENG" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Confirm" }));
    fireEvent.click(save);
    await waitFor(() => expect(m.customers).toHaveBeenCalledWith([{ customer_id: 31, country_code: "GB", subdivision_code: "ENG",
      postal_code: undefined, city: undefined, line1: undefined }]));
  });

  it("products get a code a person chose; nothing is pre-selected", async () => {
    m.detail.mockResolvedValue(detail({ products: { done: false, total: 1, missing: 1,
      items: [{ product_id: 5, name: "SaaS plan", code: "SAAS", state: "missing" }] } }));
    m.products.mockResolvedValue({ items: [{ product_id: 5, result: "created" }] });
    renderScreen();
    await chooseUk();
    const pick = await screen.findByLabelText("Tax code for SaaS plan");
    expect(pick).toHaveValue("");
    await screen.findByRole("option", { name: "DIG: Digital services" });
    fireEvent.change(pick, { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Send tax codes for approval" }));
    await waitFor(() => expect(m.products).toHaveBeenCalledWith([{ product_id: 5, tax_code_id: 3 }], "7"));
  });

  it("item 58: counts only what this company sells and bills; the rest is shown on request, with the truth about it", async () => {
    const product = (id, name, over = {}) => ({ product_id: id, name, code: null, state: "missing", ...over });
    const customer = (id, name, over = {}) => ({ customer_id: id, name, suggested: {}, ...over });
    m.detail.mockResolvedValue(detail({
      products: { done: false, total: 3, missing: 1, items: [product(5, "UK app")],
        others: { total: 9, missing: 2, items: [product(6, "India app", { billed_by: "other" }), product(7, "New app", { billed_by: "none" })] } },
      customers: { done: true, total: 2, missing: 0, items: [], here: { total: 2, missing: 0, items: [] },
        elsewhere: { missing: 1, items: [customer(41, "Kochi Foods", { billed_by: "other" })] } },
    }));
    renderScreen();
    await chooseUk();
    const products = await screen.findByTestId("setup-step-5"), customers = screen.getByTestId("setup-step-6");
    expect(products).toHaveTextContent("Products this company sells: 1 needs a tax code");
    expect(products).toHaveTextContent("Products this company sells: 1 of 3 needs a tax code.");
    expect(customers).toHaveTextContent("Every customer in the United Kingdom has a confirmed tax address (2).");
    expect(within(products).queryByText("India app")).toBeNull();
    fireEvent.click(within(products).getByRole("button", { name: /Show all organization products/, hidden: true }));
    expect(products).toHaveTextContent("These are billed by other companies and aren't affected by UK VAT.");
    expect(products).toHaveTextContent("Not billed by any company yet: finish the ones this company will bill.");
    expect(within(products).getByText("India app").closest("tr")).toHaveTextContent("Billed by another company");
    expect(within(products).getByText("New app").closest("tr")).toHaveTextContent("Not billed yet");
    expect(within(customers).queryByText("Kochi Foods")).toBeNull();                       // item 214: not needed here
    fireEvent.click(within(customers).getByRole("button", { name: "Other customers (1): not needed here", hidden: true }));
    expect(within(customers).getByText("Kochi Foods")).toBeInTheDocument();
  });

  it("item 58: a company that has billed nothing yet says so and is not shown as finished", async () => {
    const none = { done: false, total: 0, missing: 0, items: [], others: { total: 2, missing: 2, items: [] } };
    m.detail.mockResolvedValue(detail({ products: none, customers: none }));
    renderScreen();
    await chooseUk();
    expect(await screen.findByTestId("setup-step-5")).toHaveTextContent("This company has not billed a product yet");
    expect(screen.getByTestId("setup-step-6")).toHaveTextContent("No customer in the United Kingdom yet");
    expect(screen.getByTestId("setup-step-5")).not.toHaveTextContent("Done");
  });

  it("says to ask Zoiko when the switch to governed tax is not open", async () => {
    m.detail.mockResolvedValue(detail({ migrationEnabled: false }));
    renderScreen();
    await chooseUk();
    expect(screen.getByText(/Zoiko opens it once you ask/)).toBeInTheDocument();
    expect(screen.queryByTestId("migration-panel-stub")).not.toBeInTheDocument();
  });

  it("is read-only for a finance approver", async () => {
    m.detail.mockResolvedValue(detail({ customers: { done: false, total: 1, missing: 1, warning_only: true,
      items: [{ customer_id: 31, name: "Acme Ltd", suggested: { country_code: "GB" } }] } }));
    renderScreen({ role: "finance_approver" });
    expect(await screen.findByText(/Only an organization admin or a billing admin can change it/)).toBeInTheDocument();
    await chooseUk();
    expect(screen.queryByRole("button", { name: "Save number" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Save confirmed addresses/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add a company/ })).not.toBeInTheDocument();
  });
});

describe("Set up a country: existing companies (D-UKD-11, D-UKD-12)", () => {
  it("an existing company with missing details is completed on the page, only the missing fields", async () => {
    const d = detail();
    d.company = { ...d.company, missing_fields: ["address", "postcode"] };
    d.steps.company = { done: false };
    m.detail.mockResolvedValue(d);
    m.update.mockResolvedValue({ id: 7 });
    renderScreen();
    await chooseUk();
    const box = await screen.findByTestId("complete-company");
    expect(within(box).getByText(/missing: address, postcode/)).toBeInTheDocument();
    expect(within(box).queryByLabelText(/Legal name/)).not.toBeInTheDocument();
    fireEvent.change(within(box).getByLabelText(/Address/), { target: { value: "1 Fleet Street" } });
    fireEvent.change(within(box).getByLabelText(/Postcode/), { target: { value: "EC4Y 1AA" } });
    fireEvent.click(within(box).getByRole("button", { name: "Save company details" }));
    await waitFor(() => expect(m.update).toHaveBeenCalledWith(7, { address_line1: "1 Fleet Street", postal_code: "EC4Y 1AA" }));
  });

  it("a series that clashes with another governed company is explained, can be changed, and hides the switch request", async () => {
    const d = detail();
    d.steps.review.numbering = { invoice_series: "INV", credit_note_series: "CN", example: "INV/2026/00001", can_change: true,
      clash_with: ["Albion Two Ltd"], message: "Albion Two Ltd already numbers its documents with the series INV. Give this company its own series (for example UK2) in Set up a country > Review before switching it on." };
    m.detail.mockResolvedValue(d);
    m.numbering.mockResolvedValue({});
    renderScreen();
    await chooseUk();
    const box = await screen.findByTestId("setup-numbering");
    expect(within(box).getByText("INV/2026/00001")).toBeInTheDocument();
    expect(within(box).getByRole("alert")).toHaveTextContent("own series");
    expect(screen.queryByTestId("migration-panel-stub")).not.toBeInTheDocument();
    fireEvent.change(within(box).getByLabelText(/New invoice series/), { target: { value: "uk-2" } });
    fireEvent.click(within(box).getByRole("button", { name: "Save series" }));
    await waitFor(() => expect(m.numbering).toHaveBeenCalledWith(7, { invoice_series_code: "UK2", credit_note_series_code: "UK2C" }));
  });

  it.each([[false, true], [true, false]])("288: says when the series is used (applies: %s)", async (applies, shown) => {
    const d = detail();
    d.steps.review.numbering = { invoice_series: "AU2", credit_note_series: "AU2C", example: "AU2/2026/00001", can_change: true, applies, clash_with: [], message: null };
    m.detail.mockResolvedValue(d);
    renderScreen();
    await chooseUk();
    const box = await screen.findByTestId("setup-numbering");
    expect(box.textContent.includes("This series is used once automatic GST/VAT is on. Until then, invoices use the organization's series.")).toBe(shown);
  });

  it("without a clash the example number is shown and the switch request is offered", async () => {
    const d = detail();
    d.steps.review.numbering = { invoice_series: "INV", credit_note_series: "CN", example: "INV/2026/00001", can_change: true,
      clash_with: [], message: null };
    m.detail.mockResolvedValue(d);
    renderScreen();
    await chooseUk();
    expect(await screen.findByText("INV/2026/00001")).toBeInTheDocument();
    expect(screen.getByTestId("migration-panel-stub")).toBeInTheDocument();
  });
});

describe("Set up a country: the automatic code PRIMARY (item 318)", () => {
  const primary = (over = {}) => {
    const d = detail();
    d.companies = [{ ...d.companies[0], entity_code: "PRIMARY", has_issued_invoices: false, ...over }, { id: 9, name: "Other", country_code: "GB", entity_code: "UK1" }];
    m.detail.mockResolvedValue(d);
  };

  it("suggests the next free code of the country, saved with one click", async () => {
    primary();
    m.update.mockResolvedValue({ id: 7 });
    renderScreen();
    await chooseUk();
    fireEvent.click(await screen.findByRole("button", { name: "Use UK2" }));
    await waitFor(() => expect(m.update).toHaveBeenCalledWith(7, { entity_code: "UK2" }));
  });

  it.each([[{ has_issued_invoices: true }], [{ entity_code: "UK5" }]])("is not offered for %j", async (over) => {
    primary(over);
    renderScreen();
    await chooseUk();
    await screen.findByText(/The company that issues your invoices in/);
    expect(screen.queryByTestId("code-suggestion")).toBeNull();
  });
});

describe("Set up a country: number not on the company record (D-UKD-13)", () => {
  it("asks for the same number once, hides the switch request, and sends it with the recorded date", async () => {
    const d = detail({ registration: { registration_id: 4, number: "•••••6789", state: "recorded", waiting_for: null, valid_from: "2026-01-01" } });
    d.steps.registration.done = false;
    d.steps.registration.printed_on_invoices = false;
    d.steps.review.vat_number_missing = true;
    m.detail.mockResolvedValue(d);
    m.reg.mockResolvedValue({ result: "exists", registration_id: 4 });
    renderScreen();
    await chooseUk();
    expect(await screen.findByTestId("confirm-number")).toBeInTheDocument();
    expect(screen.getByTestId("vat-number-missing")).toBeInTheDocument();
    expect(screen.queryByTestId("migration-panel-stub")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/VAT registration number/, { selector: "input" }), { target: { value: "GB980780684" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm number" }));
    await waitFor(() => expect(m.reg).toHaveBeenCalledWith("GB", { seller_entity_id: 7, registration_number: "GB980780684", valid_from: "2026-01-01" }));
  });
});

describe("Set up a country: less manual work (items 203 to 225)", () => {
  const AU = { items: [
    { country: "GB", name: "United Kingdom", status: "ready", missing: [], progress: { seller_entity_id: 7, company: "Albion UK Ltd", done: 7, total: 7, finished: true } },
    { country: "AU", name: "Australia", status: "ready", missing: [] }, { country: "IN", name: "India", status: "preparing", missing: ["x"] }] };
  const auDetail = (over = {}) => {
    const d = detail();
    return { ...d, country: "AU", name: "Australia", status: "ready",
      config: { ...CONFIG, name: "Australia", in_name: "Australia", tax_label: "GST", currency: "AUD" },
      companies: [{ id: 8, name: "Albion Pty Ltd", legal_name: "Albion Pty Ltd", country_code: "AU", entity_code: "AU1" }], company: null, steps: null, ...over };
  };
  const openAu = async () => { renderScreen(); fireEvent.click(await screen.findByRole("button", { name: /Australia/ })); await waitFor(() => expect(m.detail).toHaveBeenLastCalledWith("AU", undefined)); };

  it("203: shows where each country is, and opens the list when the current one is complete", async () => {
    m.countries.mockResolvedValue({ ...AU, resume: { country: "GB", seller_entity_id: 7 } });
    const d = detail();
    m.detail.mockResolvedValue({ ...d, steps: Object.fromEntries(Object.entries(d.steps).map(([k, s]) => [k, { ...s, done: true }])) });
    renderScreen();
    const bar = await screen.findByTestId("country-switcher");
    expect(within(bar).getAllByRole("button").map((b) => b.textContent.trim())).toEqual(
      ["United Kingdom· Complete", "Australia· Ready to set up", "India· Preparing", "Set up another country"]);
    await waitFor(() => expect(within(screen.getByTestId("setup-step-1")).getByRole("button", { name: /Choose the country/ })).toHaveAttribute("aria-expanded", "true"));
  });

  it("203: the open country's count is the same number as the progress bar", async () => {
    m.countries.mockResolvedValue({ items: [{ country: "GB", name: "United Kingdom", status: "ready", missing: [],
      progress: { seller_entity_id: 99, company: "Another Ltd", done: 6, total: 7, finished: false } }], resume: null });
    renderScreen();
    await chooseUk();
    const [, done] = (await screen.findByTestId("setup-progress")).textContent.match(/^(\d) of 7 steps/);
    expect(done).not.toBe("6");
    await waitFor(() => expect(screen.getByTestId("country-switcher")).toHaveTextContent(`In progress ${done}/7`));
  });

  it("221: a link to a step opens it and scrolls to it, also when the page is already open", async () => {
    const seen = [];
    Element.prototype.scrollIntoView = function () { seen.push(this.getAttribute("data-testid")); };
    try {
      const url = "/setup?country=GB&entity=7&step=";
      render(<MemoryRouter initialEntries={[`${url}6`]}><Link to={`${url}5`}>products</Link><CountrySetupScreen user={ADMIN} /></MemoryRouter>);
      await waitFor(() => expect(seen).toEqual(["setup-step-6"]));
      fireEvent.click(screen.getByText("products"));
      await waitFor(() => expect(seen).toEqual(["setup-step-6", "setup-step-5"]));
      expect(within(screen.getByTestId("setup-step-5")).getByRole("button", { name: /Products/ })).toHaveAttribute("aria-expanded", "true");
    } finally { delete Element.prototype.scrollIntoView; }
  });

  it("217: a product that waits for approval is not counted as needing a tax code", async () => {
    m.detail.mockResolvedValue(detail({ products: { done: false, total: 2, missing: 2, others: { total: 0, missing: 0, items: [] }, items: [
      { product_id: 5, name: "UK app", code: "P5", state: "missing", billed_by: "this" }, { product_id: 6, name: "UK plan", code: "P6", state: "waiting", billed_by: "this" }] } }));
    renderScreen();
    await chooseUk();
    expect(await screen.findByTestId("setup-step-5")).toHaveTextContent("1 of 2 needs a tax code, and 1 is waiting for approval.");
  });

  it("218: lists only what is left, with the button that opens the step and who it waits for", async () => {
    m.detail.mockResolvedValue({ ...detail(), left: [
      { key: "registration", step: 3, label: "The VAT number is approved", button: "See the number", waits_for: "Ravi Kumar (Finance Approver)", advice: null },
      { key: "products", step: 5, label: "Give 1 product a tax code", button: "Choose tax codes", waits_for: null, advice: null }] });
    renderScreen();
    await chooseUk();
    const box = await screen.findByTestId("whats-left");
    expect(within(box).getByText("What's left (2)")).toBeInTheDocument();
    expect(within(box).getByText("Waiting for: Ravi Kumar (Finance Approver)")).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: "Choose tax codes" }));
    expect(within(screen.getByTestId("setup-step-5")).getByRole("button", { name: /Products/ })).toHaveAttribute("aria-expanded", "true");
  });

  it("204 to 211: suggests the code and the name, helps with the address, and shows a summary before adding", async () => {
    m.countries.mockResolvedValue(AU);
    m.detail.mockResolvedValue(auDetail());
    m.entity.mockResolvedValue({ id: 9 });
    await openAu();
    fireEvent.click(await screen.findByRole("button", { name: "Add a company in Australia" }));
    const form = screen.getByRole("form", { name: "New company" });
    const box = (name) => within(form).getByLabelText(name);
    expect(box(/Short code/)).toHaveValue("AU2");                                          // AU1 is used
    fireEvent.change(box(/Short code/), { target: { value: "au1" } });
    expect(within(form).getByText(/This short code is already used/)).toBeInTheDocument();
    fireEvent.click(within(form).getByRole("button", { name: "Use AU2" }));
    fireEvent.change(box(/Legal name/), { target: { value: "Albion" } });
    expect(within(form).getByText(/You already have Albion Pty Ltd/)).toBeInTheDocument();
    fireEvent.change(box(/Legal name/), { target: { value: "Test AU" } });
    fireEvent.click(within(form).getByRole("button", { name: 'Use "Test AU Pty Ltd"' }));
    fireEvent.change(box(/Street address/), { target: { value: "1 George St, Sydney NSW 2000, Australia" } });
    fireEvent.click(within(form).getByRole("button", { name: "Split into fields" }));
    expect([box(/Street address/).value, box(/Town or city/).value, box(/State or territory/).value, box(/Postcode/).value]).toEqual(["1 George St", "Sydney", "NSW", "2000"]);
    fireEvent.change(box(/Postcode/), { target: { value: "3000" } });
    expect(screen.getByTestId("address-state")).toHaveTextContent("Postcode 3000 is in Victoria, not New South Wales.");
    fireEvent.change(box(/Postcode/), { target: { value: "2000" } });
    fireEvent.change(box(/Contact phone/), { target: { value: "0412 345 678" } });
    fireEvent.click(within(form).getByRole("button", { name: "Use +61 412 345 678" }));
    fireEvent.submit(form);
    const check = screen.getByTestId("company-summary");
    expect(check).toHaveTextContent("Test AU Pty Ltd"); expect(check).toHaveTextContent("New South Wales");
    expect(m.entity).not.toHaveBeenCalled();
    fireEvent.click(within(check).getByRole("button", { name: "Add company" }));
    await waitFor(() => expect(m.entity).toHaveBeenCalledWith({ legal_name: "Test AU Pty Ltd", entity_code: "AU2", address_line1: "1 George St", city: "Sydney",
      subdivision_code: "NSW", postal_code: "2000", contact_phone: "+61 412 345 678", country_code: "AU" }));
  });

  it("sends the legal form that was chosen, and suggests a registered ending only when one is needed", async () => {
    m.entity.mockResolvedValue({ id: 9 });
    renderScreen();
    await chooseUk();
    fireEvent.click(await screen.findByRole("button", { name: "Add a company in the United Kingdom", hidden: true }));
    const form = screen.getByRole("form", { name: "New company", hidden: true });
    const put = (label, value) => fireEvent.change(within(form).getByLabelText(label), { target: { value } });
    const ending = () => within(form).queryByText('Use "John Smith Ltd"');
    expect([...within(form).getByLabelText("Legal form").options].map((o) => o.textContent)).toEqual(["Not set", "Limited company", "LLP", "Partnership", "Sole trader", "Other"]);
    put(/Legal name/, "John Smith");
    expect(ending()).toBeInTheDocument();                                                  // not set: as before
    for (const [value, suggested] of [["partnership", false], ["company", true], ["other", false], ["llp", true], ["sole_trader", false]]) {
      put("Legal form", value);
      expect(Boolean(ending()), value).toBe(suggested);
    }
    put(/Street address/, "10 Example Street"); put(/Town or city/, "London"); put(/Postcode/, "EC1A 1AA");
    fireEvent.submit(form);
    const check = screen.getByTestId("company-summary");
    expect(check).toHaveTextContent("Legal formSole trader");
    fireEvent.click(within(check).getByRole("button", { name: "Add company", hidden: true }));
    await waitFor(() => expect(m.entity).toHaveBeenCalledWith(expect.objectContaining({ legal_name: "John Smith", legal_form: "sole_trader", country_code: "GB" })));
  });

  it("a warning about the address never stops the company from being added", async () => {
    m.countries.mockResolvedValue(AU); m.detail.mockResolvedValue(auDetail()); m.entity.mockResolvedValue({ id: 9 });
    await openAu();
    fireEvent.click(await screen.findByRole("button", { name: "Add a company in Australia" }));
    const form = screen.getByRole("form", { name: "New company" });
    for (const [k, v] of [[/Legal name/, "X"], [/Street address/, "1 St"], [/Town or city/, "Perth"], [/State or territory/, "NSW"], [/Postcode/, "6000"]]) fireEvent.change(within(form).getByLabelText(k), { target: { value: v } });
    expect(screen.getByTestId("address-state")).toBeInTheDocument();
    fireEvent.submit(form);
    fireEvent.click(screen.getByRole("button", { name: "Add company" }));
    await waitFor(() => expect(m.entity).toHaveBeenCalledWith(expect.objectContaining({ subdivision_code: "NSW", postal_code: "6000" })));
  });

  it("214 to 216: fills rows from the customer, confirms the complete ones at once, and links to add one", async () => {
    const parts = { country_code: "GB", line1: "1 High St", city: "Leeds", subdivision_code: "ENG", postal_code: "LS1 4AP" };
    const items = [{ customer_id: 31, name: "Acme Ltd", suggested: parts }, { customer_id: 32, name: "Half Ltd", suggested: { country_code: "GB" } }];
    m.detail.mockResolvedValue(detail({ customers: { done: false, total: 2, missing: 2, items, here: { total: 2, missing: 2, items }, elsewhere: { missing: 20, items: [] } } }));
    m.customers.mockResolvedValue({ items: [{ customer_id: 31, result: "created" }] });
    renderScreen();
    await chooseUk();
    const step = screen.getByTestId("setup-step-6");
    expect(within(step).queryByLabelText("Country code")).toBeNull();                      // known from the customer: never asked again
    expect(step).toHaveTextContent("Other customers (20): not needed here");
    expect(within(step).getByRole("link", { name: /Add a customer in the United Kingdom/, hidden: true })).toHaveAttribute("href", expect.stringContaining("/billing/customers?new=1&country=GB"));
    fireEvent.click(within(step).getByRole("button", { name: "Confirm all 1", hidden: true }));
    await waitFor(() => expect(m.customers).toHaveBeenCalledWith([{ customer_id: 31, ...parts }]));
  });

  it("217: a suggested tax code counts only once the person takes it", async () => {
    m.detail.mockResolvedValue({ ...detail({ products: { done: false, total: 0, missing: 0, items: [], others: { total: 2, missing: 2, items: [
      { product_id: 5, name: "SaaS plan", state: "missing", currency: "GBP", billed_by: "none", suggested_code: { tax_code_id: 3, code: "DIG", name: "Digital services", why: '"SaaS" in its name or description' } },
      { product_id: 6, name: "Rupee plan", state: "missing", currency: "INR", billed_by: "none" }] } } }), config: { ...CONFIG, currency: "GBP" } });
    m.products.mockResolvedValue({ items: [] });
    renderScreen();
    await chooseUk();
    const step = screen.getByTestId("setup-step-5");
    expect(step).toHaveTextContent("SaaS plan"); expect(step).not.toHaveTextContent("Rupee plan");
    expect(within(step).getByRole("button", { name: "Send tax codes for approval", hidden: true })).toBeDisabled();
    fireEvent.click(within(step).getByRole("button", { name: "Use DIG", hidden: true }));
    fireEvent.click(within(step).getByRole("button", { name: "Send tax codes for approval", hidden: true }));
    await waitFor(() => expect(m.products).toHaveBeenCalledWith([{ product_id: 5, tax_code_id: 3 }], "7"));
  });

  it("225: asks Zoiko with a suggested reason, one click (item 328), then shows that it is requested", async () => {
    m.detail.mockResolvedValue(detail({ migrationEnabled: false }));
    m.open.mockResolvedValue({ state: "asked" });
    renderScreen();
    await chooseUk();
    fireEvent.click(screen.getByRole("button", { name: "Ask Zoiko to open it", hidden: true }));
    expect(screen.getByLabelText(/Why/)).toHaveValue("");
    fireEvent.click(await screen.findByRole("button", { name: "Use this reason", hidden: true }));
    expect(screen.getByLabelText(/Why/)).toHaveValue("Albion UK Ltd is ready to start automatic VAT in the United Kingdom.");
    const asked = detail({ migrationEnabled: false });
    asked.steps.review.opening = { state: "asked" };
    m.detail.mockResolvedValue(asked);
    fireEvent.click(screen.getByRole("button", { name: "Send the request", hidden: true }));
    await waitFor(() => expect(m.open).toHaveBeenCalledWith("Albion UK Ltd is ready to start automatic VAT in the United Kingdom."));
    expect(await screen.findByText("Requested · waiting for a platform admin")).toBeInTheDocument();
    expect(screen.queryByTestId("migration-panel-stub")).toBeNull();
  });

  it("items 271 and 274: customers abroad and those with only a country are confirmable here, and marked", async () => {
    const customer = (id, name, over = {}) => ({ customer_id: id, name, suggested: {}, billed_by: "this", ...over });
    m.detail.mockResolvedValue(detail({ customers: { done: true, total: 1, missing: 0, items: [], here: { total: 1, missing: 0, items: [] },
      elsewhere: { missing: 0, items: [] },
      outside: { total: 2, missing: 1, items: [customer(61, "Kiwi Ltd", { suggested: { country_code: "NZ" } })], confirmed: [{ customer_id: 62, name: "Paris SARL", country_code: "FR" }] },
      incomplete: { total: 1, items: [customer(63, "Leeds Ltd", { suggested: { country_code: "GB" } })] } } }));
    m.old.mockResolvedValue({ items: [{ customer_id: 61, result: "created", country: "NZ", warnings: [] }] });
    renderScreen();
    await chooseUk();
    const outside = await screen.findByTestId("outside-customers");
    expect(outside).toHaveTextContent("outside the United Kingdom (2)");
    expect(within(outside).getAllByText("Will be held: outside the United Kingdom")).toHaveLength(2);
    expect(outside).toHaveTextContent("Paris SARL France: address confirmed");
    expect(screen.getByTestId("incomplete-customers")).toHaveTextContent("Leeds Ltd");
    fireEvent.click(screen.getByRole("button", { name: "Use the country from the old address (1)", hidden: true }));
    expect(screen.getByTestId("old-country")).toHaveTextContent("Kiwi Ltd: New Zealand");
    expect(m.old).not.toHaveBeenCalled();                                                   // a person confirms first
    fireEvent.click(screen.getByRole("button", { name: "Yes, use this country", hidden: true }));
    await waitFor(() => expect(m.old).toHaveBeenCalledWith([61]));
  });
});
