import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

// R2-12: India GST entry in the tenant tax screens: GSTIN checksum feedback on seller registrations and customer
// tax IDs (same check as the backend), the backend's NOT_VALID status after save (masked values only), and the
// HSN/SAC field on product classification.

const { svc, current } = vi.hoisted(() => ({
  current: { user: null },
  svc: Object.fromEntries([
    "listJurisdictions", "listTaxTypes", "listPeople", "listCoverage", "listTaxCodes", "listLegalEntities",
    "listRegistrations", "createRegistration", "listLegalBases", "listClassifications", "proposeClassification",
    "searchProducts", "searchCustomers", "getCustomerTaxEvidence", "addTaxId", "retireTaxId", "recordTaxIdCheck",
    "previewClassificationImpact", "getTenantEvidenceBundle", "uploadEvidence", "decideClassification", "withdrawClassification",
  ].map((k) => [k, vi.fn()])),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("./governanceService", () => Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])));

import TaxGovernancePage from "./TaxGovernancePage";
import { resetTenantPeopleCache } from "./common";

const page = (items, next_cursor = null) => Promise.resolve({ items, next_cursor });
const BILLING = { id: 2, role: "billing_admin", organization_id: 5 };
const AUDITOR = { id: 4, role: "auditor", organization_id: 5 };
const GOOD = "27AAPFU0939F1ZV";
const BAD = "27AAPFU0939F1Z0";

function renderAt(section) {
  return render(
    <MemoryRouter initialEntries={[`/billing/tax/governance/${section}`]}>
      <Routes><Route path="/billing/tax/governance/:section" element={<TaxGovernancePage />} /></Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  current.user = BILLING;
  Object.values(svc).forEach((fn) => fn.mockReset());
  Object.keys(svc).filter((k) => k.startsWith("list")).forEach((k) => svc[k].mockImplementation(() => page([])));
  svc.listLegalEntities.mockImplementation(() => page([{ id: 10, entity_code: "MAIN", legal_name: "Acme India", tax_regime: "LEGACY_MANUAL", is_default: true, version: 1, country_code: "IN" }]));
  svc.listJurisdictions.mockImplementation(() => page([{ id: 1, code: "GB", name: "United Kingdom" }, { id: 2, code: "IN", name: "India" }]));
  svc.listTaxTypes.mockImplementation(() => page([{ id: 4, code: "VAT", name: "VAT" }, { id: 5, code: "GST", name: "GST" }]));
  svc.listPeople.mockImplementation(() => page([{ id: 2, name: "Bo Billing", role: "BILLING_ADMIN" }]));
  svc.listTaxCodes.mockResolvedValue({ items: [
    { id: 7, code: "SVC", name: "Services", supply_category: "SERVICES" },
    { id: 8, code: "GDS", name: "Goods", supply_category: "GOODS" },
    { id: 9, code: "DIG", name: "Digital services", supply_category: "DIGITAL" },
  ] });
  resetTenantPeopleCache();
});
afterEach(cleanup);

async function openRegistrationForm() {
  renderAt("registrations");
  fireEvent.click(await screen.findByRole("button", { name: "Add registration" }));
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).getByRole("option", { name: "India" })).toBeInTheDocument());
  return dialog;
}

describe("GSTIN on seller registrations", () => {
  it("shows no GSTIN feedback for a non-India registration", async () => {
    const dialog = await openRegistrationForm();
    fireEvent.change(within(dialog).getByLabelText(/^Country/), { target: { value: "GB" } });
    fireEvent.change(within(dialog).getByLabelText(/^Tax type/), { target: { value: "4" } });
    fireEvent.change(within(dialog).getByLabelText(/^Registration number/), { target: { value: "GB123" } });
    expect(within(dialog).queryByText(/check character/i)).not.toBeInTheDocument();
  });

  it("says a valid GSTIN looks valid but is not verified", async () => {
    const dialog = await openRegistrationForm();
    fireEvent.change(within(dialog).getByLabelText(/^Country/), { target: { value: "IN" } });
    fireEvent.change(within(dialog).getByLabelText(/^Tax type/), { target: { value: "5" } });
    fireEvent.change(within(dialog).getByLabelText(/^Registration number/), { target: { value: GOOD } });
    expect(await within(dialog).findByRole("status")).toHaveTextContent(/valid \(state code 27\)\. Not yet verified/);
  });

  it("flags a checksum failure live and still lets the backend decide on save", async () => {
    svc.createRegistration.mockResolvedValue({ id: 31 });
    const dialog = await openRegistrationForm();
    fireEvent.change(within(dialog).getByLabelText(/^Seller entity/), { target: { value: "10" } });
    fireEvent.change(within(dialog).getByLabelText(/^Country/), { target: { value: "IN" } });
    fireEvent.change(within(dialog).getByLabelText(/^Tax type/), { target: { value: "5" } });
    fireEvent.change(within(dialog).getByLabelText(/^Registration number/), { target: { value: BAD } });
    expect(await within(dialog).findByText(/check character/)).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText(/^Effective date of registration \(from the registration certificate\)/), { target: { value: "2025-01-01" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add registration" }));
    await waitFor(() => expect(svc.createRegistration).toHaveBeenCalledWith(expect.objectContaining({ registration_number: BAD })));
  });

  it("shows the saved registration masked with the backend's NOT_VALID status", async () => {
    svc.listRegistrations.mockImplementation(() => page([{ id: 30, jurisdiction_code: "IN", tax_type: "GST", registration_number: "***********1Z0",
      status: "ACTIVE", verification_status: "NOT_VALID", valid_from: "2025-01-01", created_by: 2, evidence_attached: false }]));
    renderAt("registrations");
    expect(await screen.findByText(/\*{11}1Z0/)).toBeInTheDocument();
    expect(screen.queryByText(BAD)).not.toBeInTheDocument();
    expect(await screen.findByText("Not valid")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(/failed validation/);
  });
});

describe("GSTIN on customer tax IDs", () => {
  async function openTaxIdForm() {
    svc.searchCustomers.mockResolvedValue({ items: [{ id: 8, display_name: "Globex India" }] });
    svc.getCustomerTaxEvidence.mockResolvedValue({ customer_id: 8, addresses: [], tax_ids: [
      { id: 90, value: "***********1Z0", id_type: "GSTIN", verification_status: "NOT_VALID" },
      { id: 91, value: "***********1ZV", id_type: "GSTIN", verification_status: "UNVERIFIED" },
    ], exemption_certificates: [] });
    renderAt("customers");
    fireEvent.change(await screen.findByRole("textbox", { name: "Customer" }), { target: { value: "glo" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    fireEvent.click(await screen.findByRole("button", { name: "Globex India" }));
    fireEvent.click(await screen.findByRole("button", { name: "Add tax ID" }));
    return screen.findByRole("dialog");
  }

  it("checks the number only when the type is GSTIN", async () => {
    const dialog = await openTaxIdForm();
    fireEvent.change(within(dialog).getByLabelText(/^Tax ID/), { target: { value: BAD } });
    expect(within(dialog).queryByText(/check character/)).not.toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText(/^Type/), { target: { value: "GSTIN" } });
    expect(await within(dialog).findByText(/check character/)).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText(/^Tax ID/), { target: { value: GOOD } });
    expect(await within(dialog).findByRole("status")).toHaveTextContent(/valid/);
  });

  it("records a person's check on the GST portal, only for a GSTIN that still needs one", async () => {
    svc.recordTaxIdCheck.mockResolvedValue({});
    const add = await openTaxIdForm();
    fireEvent.click(within(add).getByRole("button", { name: "Cancel" }));
    expect(screen.getByText(/held until the GSTIN is checked on the official GST portal/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Record GSTIN check" }));       // one button: the failed number has none
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/^What the GST portal shows/), { target: { value: "VERIFIED" } });
    fireEvent.change(within(dialog).getByLabelText(/^Date of the check/), { target: { value: "2026-12-30" } });
    fireEvent.change(within(dialog).getByLabelText(/^Name and status/), { target: { value: "Globex India, Active" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Record" }));
    await waitFor(() => expect(svc.recordTaxIdCheck).toHaveBeenCalledWith(91, {
      status: "VERIFIED", method: "Checked by a person on the official GST portal",
      response: { result: "VERIFIED", checked_on: "2026-12-30", reference: "Globex India, Active" } }));
  });

  it("surfaces NOT_VALID after save without the full number", async () => {
    await openTaxIdForm();
    expect(screen.getByText(/Failed validation/)).toBeInTheDocument();
    expect(screen.getAllByText(/\*{11}1Z/).length).toBe(2);
    expect(screen.queryByText(BAD)).not.toBeInTheDocument();
  });
});

describe("HSN / SAC on product classification", () => {
  async function openForm() {
    svc.searchProducts.mockResolvedValue({ items: [{ id: 5, name: "Consulting", code: "C1" }] });
    renderAt("classification");
    fireEvent.click(await screen.findByRole("button", { name: "Propose classification" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Product" }), { target: { value: "con" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Search" }));
    fireEvent.click(await within(dialog).findByRole("button", { name: /Consulting/ }));
    return dialog;
  }

  it.each([["services", "7", 7], ["digital services, such as software", "9", 9]])("accepts a SAC for %s and sends it with the proposal", async (_, option, codeId) => {
    svc.proposeClassification.mockResolvedValue({ id: 70 });
    const dialog = await openForm();
    await waitFor(() => expect(within(dialog).getByRole("option", { name: /SVC/ })).toBeInTheDocument());
    fireEvent.change(within(dialog).getByLabelText(/^Tax code/), { target: { value: option } });
    fireEvent.change(within(dialog).getByLabelText(/HSN \/ SAC code/), { target: { value: "998314" } });
    expect(within(dialog).queryByText(/starts with 99|does not start with 99/)).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Propose" }));
    await waitFor(() => expect(svc.proposeClassification).toHaveBeenCalledWith({ product_id: 5, tax_code_id: codeId, hsn_sac_code: "998314" }));
  });

  it("refuses a service code not starting with 99 and a 99 code for goods", async () => {
    const dialog = await openForm();
    await waitFor(() => expect(within(dialog).getByRole("option", { name: /SVC/ })).toBeInTheDocument());
    fireEvent.change(within(dialog).getByLabelText(/^Tax code/), { target: { value: "7" } });
    fireEvent.change(within(dialog).getByLabelText(/HSN \/ SAC code/), { target: { value: "847130" } });
    expect(await within(dialog).findByText(/6 digits and starts with 99/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Propose" }));
    expect(svc.proposeClassification).not.toHaveBeenCalled();
    fireEvent.change(within(dialog).getByLabelText(/^Tax code/), { target: { value: "8" } });
    fireEvent.change(within(dialog).getByLabelText(/HSN \/ SAC code/), { target: { value: "998314" } });
    expect(await within(dialog).findByText(/does not start with 99/)).toBeInTheDocument();
  });

  it("shows the saved code on the classification list", async () => {
    svc.listClassifications.mockImplementation(() => page([{ id: 70, product_id: 5, product_name: "Consulting", tax_code: "SVC",
      supply_category: "SERVICES", hsn_sac_code: "998314", status: "PROPOSED", proposed_by: 2, created_at: "2026-11-06T09:00:00Z" }]));
    renderAt("classification");
    expect(await screen.findByText(/SAC 998314/)).toBeInTheDocument();
  });

  it("an auditor cannot propose", async () => {
    current.user = AUDITOR;
    renderAt("classification");
    await screen.findByText(/Each product's tax code/);
    expect(screen.queryByRole("button", { name: "Propose classification" })).not.toBeInTheDocument();
  });
});
