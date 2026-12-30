import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { svc, current } = vi.hoisted(() => ({
  current: { user: null },
  svc: Object.fromEntries(["listIndiaEvidence", "createIndiaEvidence", "getCustomerSez", "setCustomerSez", "listLegalEntities", "searchCustomers",
    "getCustomerTaxEvidence", "listJurisdictions", "listActivations", "listRegistrations", "listReviewItems", "listProviderConnections"].map((k) => [k, vi.fn()])),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("./governanceService", () => Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])));

import TaxGovernancePage from "./TaxGovernancePage";

const ADMIN = { id: 1, role: "org_admin", organization_id: 5 };
const BILLING = { id: 2, role: "billing_admin", organization_id: 5 };
const renderAt = (section) => render(
  <MemoryRouter initialEntries={[`/billing/tax/governance/${section}`]}>
    <Routes><Route path="/billing/tax/governance/:section" element={<TaxGovernancePage />} /></Routes>
  </MemoryRouter>);
const page = (items) => Promise.resolve({ items, next_cursor: null });

beforeEach(() => {
  vi.clearAllMocks();
  for (const k of ["listLegalEntities", "listJurisdictions", "listActivations", "listRegistrations", "listReviewItems", "listProviderConnections"]) svc[k].mockImplementation(() => page([]));
  svc.listIndiaEvidence.mockResolvedValue({ kinds: [], items: [{ id: 1, kind: "SEZ_BUYER_FLAG", customer_id: 9, buyer_status: "YES", created_at: "2026-12-08T10:00:00" }] });
  svc.createIndiaEvidence.mockResolvedValue({ id: 2 });
  svc.getCustomerSez.mockResolvedValue({ customer_id: 9, is_sez: null, indian_address: true });
  svc.setCustomerSez.mockResolvedValue({ customer_id: 9, is_sez: true });
  svc.searchCustomers.mockImplementation(() => page([{ id: 9, display_name: "Acme India" }]));
  svc.getCustomerTaxEvidence.mockResolvedValue({ addresses: [{ id: 1, role: "BILLING", country_code: "IN", subdivision_code: "MH" }], tax_ids: [], certificates: [], exemption_certificates: [] });
});
afterEach(cleanup);

describe("India evidence", () => {
  it("lists recorded evidence and records a seller LUT through the API", async () => {
    current.user = ADMIN;
    svc.listLegalEntities.mockImplementation(() => page([{ id: 4, entity_code: "MAIN", legal_name: "Acme Ltd" }]));
    renderAt("india-evidence");
    expect(await screen.findByText(/SEZ buyer flag/i)).toBeInTheDocument();
    fireEvent.change(await screen.findByLabelText("Reference number"), { target: { value: "LUT-1" } });
    fireEvent.change(screen.getByLabelText("Valid from"), { target: { value: "2026-04-01" } });
    fireEvent.change(screen.getByLabelText("Valid to"), { target: { value: "2027-03-31" } });
    fireEvent.click(screen.getByRole("button", { name: "Record evidence" }));
    await waitFor(() => expect(svc.createIndiaEvidence).toHaveBeenCalled());
    expect(svc.createIndiaEvidence.mock.calls[0][0]).toMatchObject({ kind: "LUT_BOND", reference: "LUT-1", valid_from: "2026-04-01" });
  });

  it("is hidden from other tenant roles and never calls the API", async () => {
    current.user = BILLING;
    renderAt("india-evidence");
    await waitFor(() => expect(screen.queryByRole("link", { name: "India evidence" })).not.toBeInTheDocument());
    expect(svc.listIndiaEvidence).not.toHaveBeenCalled();
  });

  it("shows the SEZ question for a customer with an Indian address and saves Yes", async () => {
    current.user = ADMIN;
    renderAt("customers");
    fireEvent.click(await screen.findByRole("button", { name: "Search" }));
    fireEvent.click(await screen.findByRole("button", { name: "Acme India" }));
    const yes = await screen.findByLabelText("Yes");
    fireEvent.click(yes);
    await waitFor(() => expect(svc.setCustomerSez).toHaveBeenCalledWith(9, true));
    expect(await screen.findByText(/INDIA_SEZ_RULES_NOT_APPROVED/)).toBeInTheDocument();
  });

  it("an answer given before the saved one has loaded stays on the screen", async () => {
    current.user = ADMIN;
    let loaded;
    svc.getCustomerSez.mockReturnValue(new Promise((resolve) => { loaded = resolve; }));
    renderAt("customers");
    fireEvent.click(await screen.findByRole("button", { name: "Search" }));
    fireEvent.click(await screen.findByRole("button", { name: "Acme India" }));
    fireEvent.click(await screen.findByLabelText("Yes"));
    await screen.findByText(/INDIA_SEZ_RULES_NOT_APPROVED/);
    await act(async () => loaded({ customer_id: 9, is_sez: null }));
    expect(screen.getByText(/INDIA_SEZ_RULES_NOT_APPROVED/)).toBeInTheDocument();
    expect(screen.getByLabelText("Yes")).toBeChecked();
  });

  it("does not show the SEZ question for a customer without an Indian address", async () => {
    current.user = ADMIN;
    svc.getCustomerTaxEvidence.mockResolvedValue({ addresses: [{ id: 1, role: "BILLING", country_code: "GB" }], tax_ids: [], exemption_certificates: [] });
    renderAt("customers");
    fireEvent.click(await screen.findByRole("button", { name: "Search" }));
    fireEvent.click(await screen.findByRole("button", { name: "Acme India" }));
    await screen.findByText("Addresses");
    expect(screen.queryByText("Buyer is an SEZ unit")).not.toBeInTheDocument();
    expect(svc.getCustomerSez).not.toHaveBeenCalled();
  });
});
