import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { current, svc } = vi.hoisted(() => ({
  current: { user: { id: 1, role: "org_admin", organization_id: 5 } },
  svc: { listLegalEntities: vi.fn(), getRegimeEligibility: vi.fn(), listPeople: vi.fn() },
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("./governanceService", async (importOriginal) => ({ ...(await importOriginal()), ...Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])) }));

import TaxGovernancePage from "./TaxGovernancePage";
import { entityIncomplete, entityTitle } from "./EntityScreens";

const ent = (o) => ({ id: 1, entity_code: "MAIN", legal_name: "Acme Ltd", country_code: "GB", tax_regime: "LEGACY_MANUAL", is_default: true, version: 1, ...o });
const mount = (section) => render(
  <MemoryRouter initialEntries={[`/billing/tax/governance/${section}`]}>
    <Routes>
      <Route path="/billing/tax/governance/:section" element={<TaxGovernancePage />} />
      <Route path="/billing/approvals" element={<p>approvals inbox</p>} />
    </Routes>
  </MemoryRouter>);

beforeEach(() => {
  svc.listLegalEntities.mockResolvedValue({ items: [ent()], next_cursor: null });
  svc.getRegimeEligibility.mockResolvedValue({ would_qualify: false, unmet_conditions: ["No active registration"], effective_activations: [] });
  svc.listPeople.mockResolvedValue({ items: [], next_cursor: null });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Tax governance header and tabs", () => {
  it("describes the routing: activations by Zoiko, other proposals by the Finance Approver or Org Admin", async () => {
    mount("overview");
    expect(await screen.findByText(/Tax activations are approved by Zoiko\. Other proposals are approved by your Finance Approver, or, if you have none, by another Org Admin/)).toBeInTheDocument();
  });

  it("collapses the advanced tabs under Advanced and drops the Finance Approver queue tab", async () => {
    mount("overview");
    await screen.findByText("Acme Ltd (GB)", { exact: false });
    const advanced = screen.getByTestId("advanced-tabs");
    expect(advanced.open).toBe(false);
    ["MFA", "Shadow compare", "Retroactive analysis", "Remediation", "Reference rates"].forEach((l) => expect(within(advanced).getByText(l)).toBeInTheDocument());
    expect(screen.queryByText("Finance Approver queue")).toBeNull();
    expect(screen.queryByRole("link", { name: "Approvals" })).toBeNull();
  });

  it("opens Advanced when one of its routes is the current one (routes keep working)", async () => {
    mount("shadow");
    expect((await screen.findByTestId("advanced-tabs")).open).toBe(true);
  });

  it("the old approvals route goes to the Approvals page", async () => {
    mount("approvals");
    expect(await screen.findByText("approvals inbox")).toBeInTheDocument();
  });

  it("provider and governed-only tabs show only when an entity is governed", async () => {
    mount("overview");
    await screen.findByText("Acme Ltd (GB)", { exact: false });
    expect(screen.queryByRole("link", { name: "Provider connections" })).toBeNull();
    cleanup();
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ tax_regime: "GOVERNED" })], next_cursor: null });
    mount("overview");
    expect(await screen.findByRole("link", { name: "Provider connections" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Failed calculations" })).toBeInTheDocument();
  });

  it("the API sends the regime as the enum value (\"governed\"): governed-only tabs show for it too", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ tax_regime: "governed" })], next_cursor: null });
    mount("overview");
    expect(await screen.findByRole("link", { name: "Provider connections" })).toBeInTheDocument();
  });
});

describe("Overview seller entity title", () => {
  it("shows the legal name and country", async () => {
    mount("overview");
    expect(await screen.findByText("Acme Ltd (GB)", { exact: false })).toBeInTheDocument();
    expect(screen.queryByText("Complete this entity")).toBeNull();
  });

  it("an incomplete entity (NA) says Complete this entity and links to Legal entities", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ legal_name: "NA", country_code: "NA" })], next_cursor: null });
    mount("overview");
    const link = await screen.findByRole("link", { name: "Complete this entity" });
    expect(link).toHaveAttribute("href", "/billing/tax/governance/entities");
    expect(screen.queryByText(/NA \(/)).toBeNull();
  });

  it("completeness rules", () => {
    expect(entityIncomplete(ent())).toBe(false);
    expect(entityIncomplete(ent({ legal_name: "N/A" }))).toBe(true);
    expect(entityIncomplete(ent({ legal_name: "" }))).toBe(true);
    expect(entityIncomplete(ent({ country_code: "" }))).toBe(true);
    expect(entityTitle(ent({ country_code: "in" }))).toBe("Acme Ltd (IN)");
  });
});
