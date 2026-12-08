import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { svc, current, save } = vi.hoisted(() => ({
  current: { user: null },
  save: vi.fn(),
  svc: Object.fromEntries(["getLiabilityReport", "getRuleHistoryReport", "getFailedCalculationsReport", "listLegalEntities", "listActivations", "listRegistrations", "listReviewItems", "listProviderConnections"].map((k) => [k, vi.fn()])),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("./governanceService", () => Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])));
vi.mock("../tax-control-center/shared", async (importOriginal) => ({ ...(await importOriginal()), saveFile: (...a) => save(...a) }));

import TaxGovernancePage from "./TaxGovernancePage";

const ADMIN = { id: 1, role: "org_admin", organization_id: 5 };
const APPROVER = { id: 3, role: "finance_approver", organization_id: 5 };
const BILLING = { id: 2, role: "billing_admin", organization_id: 5 };
const REPORT = {
  basis: "Tax collected is a liability payable to the tax authority.", note: "Credit notes reduce the liability.",
  rows: [{ seller: "MAIN", authority: "HMRC", currency: "GBP", period: "2026-11", documents: 2, tax_collected: "40.00", tax_credited: "10.00", net_liability: "30.00" }],
  by_currency: { GBP: { tax_collected: "40.00", tax_credited: "10.00", net_liability: "30.00" } },
  evidence_sha256: "abc123",
};
const renderAt = (section) => render(
  <MemoryRouter initialEntries={[`/billing/tax/governance/${section}`]}>
    <Routes><Route path="/billing/tax/governance/:section" element={<TaxGovernancePage />} /></Routes>
  </MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  for (const k of ["listLegalEntities", "listActivations", "listRegistrations", "listReviewItems", "listProviderConnections"]) svc[k].mockResolvedValue({ items: [], next_cursor: null });
  svc.getLiabilityReport.mockImplementation((f, t, fmt) => Promise.resolve(fmt === "csv" ? "seller,authority\nMAIN,HMRC\n" : REPORT));
  svc.getRuleHistoryReport.mockResolvedValue({ items: [{ component_code: "VAT", rate_source: "REGISTRY", jurisdiction: "GB", rate_percent: "20", rate_version_id: 4, documents: 2, valid_from: "2026-01-01", valid_to: null }], note: "Rates actually applied." });
  svc.getFailedCalculationsReport.mockResolvedValue({ total: 3, by_reason: [{ code: "BUYER_NOT_VERIFIED", count: 3, owner: "Billing admin", severity: "MEDIUM", next_action: "Verify the buyer" }], note: "Re-quote to clear." });
});
afterEach(cleanup);

describe("tenant tax reports", () => {
  it("shows liabilities as a liability with backend figures and the evidence seal", async () => {
    current.user = ADMIN;
    renderAt("liabilities");
    expect(await screen.findByText("HMRC")).toBeInTheDocument();
    expect(screen.getByText(/liability owed to the authority, not revenue/i)).toBeInTheDocument();
    expect(screen.getAllByText("£30.00").length).toBeGreaterThan(0);
    expect(screen.getByText(/abc123/)).toBeInTheDocument();
  });

  it("exports through the audited csv endpoint", async () => {
    current.user = APPROVER;
    renderAt("liabilities");
    await screen.findByText("HMRC");
    fireEvent.click(screen.getByRole("button", { name: /export csv/i }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(svc.getLiabilityReport).toHaveBeenCalledWith(expect.any(String), expect.any(String), "csv");
    expect(save.mock.calls[0][1]).toContain("MAIN,HMRC");
  });

  it("shows rule history and the failed-calculation queue with owner, severity and next action", async () => {
    current.user = ADMIN;
    renderAt("rule-history");
    expect(await screen.findByText("VAT")).toBeInTheDocument();
    cleanup();
    renderAt("failed-calculations");
    expect(await screen.findByText("BUYER_NOT_VERIFIED")).toBeInTheDocument();
    expect(screen.getByText("Billing admin")).toBeInTheDocument();
    expect(screen.getByText("Verify the buyer")).toBeInTheDocument();
  });

  it("has empty and error states", async () => {
    current.user = ADMIN;
    svc.getLiabilityReport.mockResolvedValue({ ...REPORT, rows: [], by_currency: {} });
    renderAt("liabilities");
    expect(await screen.findByText(/No issued documents with tax in this period/)).toBeInTheDocument();
    cleanup();
    svc.getFailedCalculationsReport.mockRejectedValue(new Error("boom"));
    renderAt("failed-calculations");
    expect(await screen.findByText("boom")).toBeInTheDocument();
  });

  it("hides the menu items from other tenant roles and never calls the API", async () => {
    current.user = BILLING;
    renderAt("liabilities");
    await waitFor(() => expect(screen.queryByRole("link", { name: "Tax liabilities" })).not.toBeInTheDocument());
    expect(screen.queryByRole("link", { name: "Rule history" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Failed calculations" })).not.toBeInTheDocument();
    expect(svc.getLiabilityReport).not.toHaveBeenCalled();
  });

  it("shows the menu items to org admins", async () => {
    current.user = ADMIN;
    renderAt("liabilities");
    expect(await screen.findByRole("link", { name: "Tax liabilities" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Rule history" })).toBeInTheDocument();
  });
});
