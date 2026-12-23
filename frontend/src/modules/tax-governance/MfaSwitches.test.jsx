import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { axe } from "../../test/a11y";

// MFA server switches (23 Dec 2026): TENANT_MFA_ENABLED hides the MFA item and shows a message at its address.

const { svc, current, flags } = vi.hoisted(() => ({
  current: { user: null },
  flags: { tenantEnabled: true, staffRequired: true },
  svc: Object.fromEntries([
    "listJurisdictions", "listTaxTypes", "listPeople", "listCoverage", "listTaxCodes", "listLegalEntities", "getRegimeEligibility",
    "listRegimeChanges", "listRegistrations", "listLegalBases", "listActivations", "listProviderConnections", "listClassifications",
    "getMfaStatus", "listMfaUsers", "getIndiaNotices",
  ].map((k) => [k, vi.fn()])),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("./governanceService", () => Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])));
vi.mock("../../service/mfaSettings", () => ({
  useMfaSettings: () => ({ ...flags, loaded: true }), loadMfaSettings: vi.fn(), resetMfaSettings: vi.fn(),
}));

import TaxGovernancePage from "./TaxGovernancePage";
import MfaOffBanner from "../../components/MfaOffBanner";
import { resetTenantPeopleCache } from "./common";

const page = (items) => Promise.resolve({ items, next_cursor: null });
const renderAt = (section) => render(
  <MemoryRouter initialEntries={[`/billing/tax/governance/${section}`]}>
    <Routes><Route path="/billing/tax/governance/:section" element={<TaxGovernancePage />} /></Routes>
  </MemoryRouter>,
);

beforeEach(() => {
  current.user = { id: 1, role: "org_admin", organization_id: 5 };
  flags.tenantEnabled = true; flags.staffRequired = true;
  Object.values(svc).forEach((fn) => fn.mockReset());
  Object.keys(svc).filter((k) => k.startsWith("list")).forEach((k) => svc[k].mockImplementation(() => page([])));
  svc.getRegimeEligibility.mockResolvedValue({ would_qualify: false, unmet_conditions: [], effective_activations: [], backing_activations: [] });
  svc.getMfaStatus.mockResolvedValue({ enrolled: false });
  svc.getIndiaNotices.mockResolvedValue({ einvoice_2027: null });
  resetTenantPeopleCache();
});
afterEach(cleanup);

describe("TENANT_MFA_ENABLED", () => {
  it("on (default): the MFA item is in the Setup list and its page works as before", async () => {
    renderAt("mfa");
    expect(await screen.findByRole("link", { name: /^MFA$/ })).toBeInTheDocument();
    expect(screen.queryByTestId("mfa-off-message")).toBeNull();
  });

  it("off: the MFA item is hidden from the navigation", async () => {
    flags.tenantEnabled = false;
    renderAt("entities");
    await screen.findByRole("navigation", { name: "Setup pages" });
    expect(screen.queryByRole("link", { name: /^MFA$/ })).toBeNull();
    expect(screen.getByRole("link", { name: /Legal entities/ })).toBeInTheDocument();
  });

  it("off: the direct address shows the message and a link back to Tax overview (no redirect)", async () => {
    flags.tenantEnabled = false;
    renderAt("mfa");
    const note = await screen.findByTestId("mfa-off-message");
    expect(note).toHaveTextContent("MFA is turned off for this platform.");
    expect(screen.getByRole("link", { name: "Back to Tax overview" })).toHaveAttribute("href", "/billing/tax/governance/overview");
    expect(svc.getMfaStatus).not.toHaveBeenCalled();                      // the enrolment screen is not even loaded
  });

  it("off: the message page has no serious or critical axe violations", async () => {
    flags.tenantEnabled = false;
    const { container } = renderAt("mfa");
    await screen.findByTestId("mfa-off-message");
    const results = await axe(container);
    expect(results.violations.filter((v) => ["serious", "critical"].includes(v.impact))).toEqual([]);
  });
});

describe("the amber banner (Super Admins only)", () => {
  it.each([[true, true, false], [false, true, true], [true, false, true], [false, false, true]])(
    "tenant %s, staff %s: shown = %s for a Super Admin", (tenantEnabled, staffRequired, shown) => {
      Object.assign(flags, { tenantEnabled, staffRequired });
      render(<MfaOffBanner role="super_admin" />);
      expect(!!screen.queryByTestId("mfa-off-banner")).toBe(shown);
      if (shown) expect(screen.getByTestId("mfa-off-banner")).toHaveTextContent("MFA is turned off on this server. Turn it back on before go-live.");
    });

  it("is never shown to customers, even with MFA off", () => {
    Object.assign(flags, { tenantEnabled: false, staffRequired: false });
    for (const role of ["org_admin", "billing_admin", "finance_approver", "auditor"]) {
      const { unmount } = render(<MfaOffBanner role={role} />);
      expect(screen.queryByTestId("mfa-off-banner")).toBeNull();
      unmount();
    }
  });
});
