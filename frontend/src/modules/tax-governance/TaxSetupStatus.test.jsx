import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { svc } = vi.hoisted(() => ({
  svc: { listLegalEntities: vi.fn(), listRegistrations: vi.fn(), listActivations: vi.fn(), listRegimeChanges: vi.fn(), getRegimeEligibility: vi.fn(), listPeople: vi.fn() },
}));
vi.mock("./governanceService", async (importOriginal) => ({ ...(await importOriginal()), ...Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])) }));

import { axe } from "../../test/a11y";
import { OverviewScreen } from "./EntityScreens";
import TaxSetupStatus from "./TaxSetupStatus";
import { ReportsScreen } from "./ReportsScreen";

const ent = (o) => ({ id: 1, entity_code: "MAIN", legal_name: "Acme Ltd", country_code: "GB", tax_regime: "LEGACY_MANUAL", is_default: true, ...o });
const none = { items: [], next_cursor: null };
beforeEach(() => {
  svc.listLegalEntities.mockResolvedValue({ items: [ent()], next_cursor: null });
  svc.listRegistrations.mockResolvedValue(none);
  svc.listActivations.mockResolvedValue(none);
  svc.listRegimeChanges.mockResolvedValue(none);
  svc.getRegimeEligibility.mockResolvedValue({ would_qualify: false, unmet_conditions: ["No active registration"], effective_activations: [] });
  svc.listPeople.mockResolvedValue(none);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Tax overview status block", () => {
  it("shows each entity's regime and its five setup steps", async () => {
    render(<MemoryRouter><TaxSetupStatus /></MemoryRouter>);
    expect(await screen.findByText("Tax status and setup")).toBeInTheDocument();
    expect(await screen.findByText(/1 of 5 steps done/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add registration" })).toHaveAttribute("href", "/billing/tax/governance/registrations");
    expect(screen.getByRole("link", { name: "Open Governed tax" })).toHaveAttribute("href", "/billing/tax/governance/overview");
  });

  it("shows nothing when the entities cannot be read (a role without access)", async () => {
    svc.listLegalEntities.mockRejectedValue(Object.assign(new Error("no"), { status: 403 }));
    const { container } = render(<MemoryRouter><TaxSetupStatus /></MemoryRouter>);
    await new Promise((r) => setTimeout(r, 30));
    expect(container).toBeEmptyDOMElement();
  });
});

describe("Reports in one place", () => {
  it("the governed Reports page links to the sidebar's Tax reports", async () => {
    svc.listPeople.mockResolvedValue(none);
    render(<MemoryRouter><ReportsScreen user={{ role: "org_admin" }} /></MemoryRouter>);
    expect(await screen.findByRole("link", { name: "Tax reports" })).toHaveAttribute("href", "/billing/tax/reports");
  });
});

const WCAG = { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] }, rules: { "color-contrast": { enabled: false } } };

describe("axe (WCAG 2.2 AA, what jsdom can check)", () => {
  it("Tax overview status block, incomplete and complete entities", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent(), ent({ id: 2, entity_code: "NA", legal_name: "NA", is_default: false })], next_cursor: null });
    const { container } = render(<MemoryRouter><TaxSetupStatus /></MemoryRouter>);
    await screen.findAllByText(/steps done/);
    expect(await axe(container, WCAG)).toHaveNoViolations();
  });

  it("Governed tax Overview with the setup stepper", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ legal_name: "NA" })], next_cursor: null });
    const { container } = render(<MemoryRouter><OverviewScreen user={{ role: "org_admin" }} /></MemoryRouter>);
    await screen.findByText("Details missing");
    await screen.findAllByText(/steps done/);
    expect(await axe(container, WCAG)).toHaveNoViolations();
  });
});
