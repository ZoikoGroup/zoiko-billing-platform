import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const current = { user: null };
vi.mock("../../api/client", () => ({ getStoredUser: () => current.user }));
vi.mock("./pilotService", () => ({ getReadiness: vi.fn(), getPilotTenants: vi.fn(), getPilotReconciliations: vi.fn(), getFilingPreview: vi.fn(), tickTenantTest: vi.fn() }));

import { getPilotReconciliations, getPilotTenants, getReadiness } from "./pilotService";
import PilotReadinessPage from "./PilotReadinessPage";

const wrap = () => render(<MemoryRouter><PilotReadinessPage /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  getReadiness.mockResolvedValue({ notice: "Information only. Readiness approves nothing.", items: [{ scope_id: 1, title: "UK VAT", state: "INVENTORY", met: 0, total: 1,
    preconditions: [{ key: "approved_pack", label: "Approved rule-pack version", status: "NOT_MET", owner_role: "Tax Lead", detail: "No approved pack" }] }] });
  getPilotTenants.mockResolvedValue({ items: [] });
  getPilotReconciliations.mockResolvedValue({ items: [] });
});

describe("Pilot readiness", () => {
  it("shows each precondition with status and owner, and says nothing is approved", async () => {
    current.user = { platform_role: "auditor" };
    wrap();
    expect(await screen.findByText("Approved rule-pack version")).toBeInTheDocument();
    expect(screen.getByText("Not met")).toBeInTheDocument();
    expect(screen.getByText("Tax Lead")).toBeInTheDocument();
    expect(screen.getByText(/Readiness approves nothing/)).toBeInTheDocument();
    expect(screen.getByText(/No pilot tenants are named/)).toBeInTheDocument();
  });
  it("is closed to other roles and never calls the API", () => {
    current.user = { platform_role: "finance_readonly" };
    wrap();
    expect(screen.getByRole("alert")).toHaveTextContent("No access to Pilot readiness");
    expect(getReadiness).not.toHaveBeenCalled();
  });
  it("UK Part D: shows the country launch list, each row with status, owner and link, and approves nothing", async () => {
    current.user = { platform_role: "tax_publisher" };
    getReadiness.mockResolvedValue({ items: [], launch: { country: "GB", name: "United Kingdom", notice: "Information only. This list approves nothing and switches nothing on.",
      rows: [
        { key: "rule_pack", label: "Rule pack GB-VAT-DOMESTIC-SERVICES version 3 active", done: false, owner: "Tax Publisher", link: "/super-admin/tax/rule-packs" },
        { key: "stripe_connect", label: "Stripe Connect configured", done: true, owner: "Operations", link: "/super-admin/launch-readiness", detail: "yes" },
      ],
      pilots: [{ organization_id: 4, organization: "Pilot Org", status: "ACTIVE", progress: { companies: 1, governed: 0, approved_sale_types: 2 } }] } });
    wrap();
    const box = await screen.findByTestId("country-launch");
    expect(box).toHaveTextContent("Country launch: United Kingdom");
    expect(box).toHaveTextContent("Country tax setup: 1 of 2");
    expect(screen.getByRole("link", { name: "Open the screen" })).toHaveAttribute("href", "/super-admin/tax/rule-packs");
    expect(screen.getByText("Not done")).toBeInTheDocument();
    expect(screen.getByText(/approves nothing and switches nothing on/)).toBeInTheDocument();
    expect(screen.getByText(/Pilot Org: ACTIVE, 1 UK company, 0 on governed tax, 2 sale type/)).toBeInTheDocument();
  });
});
