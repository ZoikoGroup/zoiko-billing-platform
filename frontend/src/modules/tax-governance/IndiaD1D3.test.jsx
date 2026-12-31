import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

// India D3 (turnover band, SAC wording) and D2 (1 Jan 2027 notice), 23 Dec 2026. All behind flags that default OFF.

const { svc, current } = vi.hoisted(() => ({
  current: { user: null },
  svc: Object.fromEntries([
    "listJurisdictions", "listTaxTypes", "listPeople", "listCoverage", "listTaxCodes", "listLegalEntities", "createLegalEntity",
    "updateLegalEntity", "setDefaultLegalEntity", "getRegimeEligibility", "listRegimeChanges", "listRegistrations", "listLegalBases",
    "listActivations", "listProviderConnections", "listClassifications", "getIndiaNotices",
  ].map((k) => [k, vi.fn()])),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("./governanceService", () => Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])));

import TaxGovernancePage from "./TaxGovernancePage";
import India2027Notice from "./IndiaNotice";
import { HSN_SAC_MESSAGES, checkHsnSac } from "./indiaGst";
import { resetTenantPeopleCache } from "./common";

const page = (items) => Promise.resolve({ items, next_cursor: null });
const NOTICE_TEXT = "From 1 January 2027, e-invoicing also covers reverse-charge purchases from unregistered suppliers and imports of services. Zoiko Billing does not create these documents yet.";
const ON = { einvoice_2027: { effective_from: "2027-01-01", source: "04/2026-CT", text: NOTICE_TEXT } };
const indiaEntity = { id: 10, entity_code: "IN1", legal_name: "Acme India", tax_regime: "LEGACY_MANUAL", is_default: true, version: 3, country_code: "IN", subdivision_code: "TS", timezone: "Asia/Kolkata" };

const renderAt = (section) => render(
  <MemoryRouter initialEntries={[`/billing/tax/governance/${section}`]}>
    <Routes><Route path="/billing/tax/governance/:section" element={<TaxGovernancePage />} /></Routes>
  </MemoryRouter>,
);

beforeEach(() => {
  // No server here. A real request fails late, even after the last test, and that breaks the whole run.
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("no network in this test"))));
  current.user = { id: 1, role: "org_admin", organization_id: 5 };
  Object.values(svc).forEach((fn) => fn.mockReset());
  Object.keys(svc).filter((k) => k.startsWith("list")).forEach((k) => svc[k].mockImplementation(() => page([])));
  svc.listLegalEntities.mockImplementation(() => page([indiaEntity]));
  svc.listJurisdictions.mockImplementation(() => page([{ id: 1, code: "IN", name: "India" }]));
  svc.getRegimeEligibility.mockResolvedValue({ would_qualify: false, unmet_conditions: [], effective_activations: [], backing_activations: [] });
  svc.getIndiaNotices.mockResolvedValue({ einvoice_2027: null });
  resetTenantPeopleCache();
});
afterEach(cleanup);

describe("D2: the 1 January 2027 notice (flag india_2027_einvoice_notice)", () => {
  it("flag OFF: nothing is shown", async () => {
    render(<India2027Notice />);
    await waitFor(() => expect(svc.getIndiaNotices).toHaveBeenCalled());
    expect(screen.queryByTestId("india-2027-notice")).toBeNull();
  });
  it("flag ON: the dated notice text with its source", async () => {
    svc.getIndiaNotices.mockResolvedValue(ON);
    render(<India2027Notice />);
    const note = await screen.findByTestId("india-2027-notice");
    expect(note).toHaveTextContent(NOTICE_TEXT);
    expect(note).toHaveTextContent("04/2026-CT");
  });
  it("a failed request shows nothing and is not an error", async () => {
    svc.getIndiaNotices.mockRejectedValue(new Error("403"));
    render(<India2027Notice />);
    await waitFor(() => expect(svc.getIndiaNotices).toHaveBeenCalled());
    expect(screen.queryByTestId("india-2027-notice")).toBeNull();
  });
  it("is shown on the Tax overview only for a company in India", async () => {
    svc.getIndiaNotices.mockResolvedValue(ON);
    renderAt("overview");
    expect(await screen.findByTestId("india-2027-notice")).toBeInTheDocument();
    cleanup();
    svc.listLegalEntities.mockImplementation(() => page([{ ...indiaEntity, country_code: "GB" }]));
    svc.getIndiaNotices.mockClear();
    renderAt("overview");
    await screen.findByTestId("regime-pill");
    expect(screen.queryByTestId("india-2027-notice")).toBeNull();
    expect(svc.getIndiaNotices).not.toHaveBeenCalled();
  });
});

const BAND_HINT = "Used to decide how many digits your service SAC needs. 6 digits always work. 4 digits are accepted only for a company up to Rs 5 crore (Notification 78/2020-CT), and only when Zoiko has turned this on for your organization. Zoiko sends 6-digit SAC codes on e-invoices.";

describe("D3: the turnover band on the India company", () => {
  const openEdit = async () => {
    renderAt("entities");
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    return screen.findByRole("dialog");
  };

  it("an India company shows the band field with its one-line explanation; the list shows it", async () => {
    const dialog = await openEdit();
    const band = within(dialog).getByLabelText(/Aggregate turnover/);
    expect(band).toHaveValue("unknown");
    expect(within(dialog).getByText(BAND_HINT)).toBeInTheDocument();
  });

  // The screen is never told the SAC flag: test_the_company_screen_gets_the_same_data_with_the_sac_flag_off_and_on
  // (backend/tests/test_tax_india_d1_d3.py) pins that, so this text is what people see with the flag off and on.
  it.each(["unknown", "upto_5cr", "above_5cr"])("the hint reads the same for band %s", async (band) => {
    svc.listLegalEntities.mockImplementation(() => page([{ ...indiaEntity, aggregate_turnover_band: band }]));
    const dialog = await openEdit();
    expect(within(dialog).getByLabelText(/Aggregate turnover/)).toHaveValue(band);
    expect(within(dialog).getByText(BAND_HINT)).toBeInTheDocument();
  });

  it("saving unchanged does not send the band; choosing one sends it", async () => {
    svc.updateLegalEntity.mockResolvedValue({ ...indiaEntity });
    let dialog = await openEdit();
    fireEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(svc.updateLegalEntity).toHaveBeenCalled());
    expect(svc.updateLegalEntity.mock.calls[0][1]).not.toHaveProperty("aggregate_turnover_band");
    cleanup(); svc.updateLegalEntity.mockClear();
    dialog = await openEdit();
    fireEvent.change(within(dialog).getByLabelText(/Aggregate turnover/), { target: { value: "upto_5cr" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(svc.updateLegalEntity).toHaveBeenCalled());
    expect(svc.updateLegalEntity.mock.calls[0][1]).toMatchObject({ aggregate_turnover_band: "upto_5cr", expected_version: 3 });
  });

  it("a company outside India has no band field", async () => {
    svc.listLegalEntities.mockImplementation(() => page([{ ...indiaEntity, country_code: "GB", subdivision_code: null, timezone: "Europe/London" }]));
    const dialog = await openEdit();
    expect(within(dialog).queryByLabelText(/Aggregate turnover/)).toBeNull();
  });
});

describe("D3: the SAC messages name the rule", () => {
  it("the SAC error names 78/2020-CT and the Rs 5 crore band; a 4-digit 99xx is left to the server", () => {
    expect(HSN_SAC_MESSAGES.SAC_INVALID).toBe("A service SAC has 6 digits and starts with 99. 4 digits are accepted only for a company up to Rs 5 crore (Notification 78/2020-CT), and only when Zoiko has turned this on for your organization.");
    expect(checkHsnSac("9983", true)).toBeNull();
    expect(checkHsnSac("1234", true)).toBe("SAC_INVALID");
    expect(checkHsnSac("998314", true)).toBeNull();
    expect(checkHsnSac("99831", true)).toBe("SAC_INVALID");
  });
});
