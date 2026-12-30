import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { svc, companies, listApprovals, current } = vi.hoisted(() => ({
  companies: vi.fn(), listApprovals: vi.fn(), current: { role: "org_admin" },
  svc: { listLegalEntities: vi.fn(), listRegistrations: vi.fn(), listActivations: vi.fn(), listRegimeChanges: vi.fn(), getRegimeEligibility: vi.fn(), listPeople: vi.fn() },
}));
vi.mock("./governanceService", async (importOriginal) => ({ ...(await importOriginal()), ...Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])) }));

vi.mock("./companySetupService", () => ({ getCompaniesSetup: () => companies() }));
vi.mock("../../service/approvalsService", async (o) => ({ ...(await o()), listApprovals: (...a) => listApprovals(...a) }));
vi.mock("../../api/client", async (o) => ({ ...(await o()), getStoredUser: () => ({ id: 1, role: current.role }) }));

import { axe } from "../../test/a11y";
import { OverviewScreen } from "./EntityScreens";
import TaxSetupStatus from "./TaxSetupStatus";
import { ReportsScreen } from "./ReportsScreen";

const ent = (o) => ({ id: 1, entity_code: "MAIN", legal_name: "Acme Ltd", country_code: "GB", tax_regime: "LEGACY_MANUAL", is_default: true, ...o });
const NEXT = { step: "registration", label: "Add the tax registration", button: "Add registration", waits_for: "you", mine: true, advice: "", link: "/billing/tax/governance/country-setup?country=GB&entity=1&step=registration" };
const row = (id, o = {}) => ({ entity_id: id, name: "Acme Ltd", country: "GB", country_name: "United Kingdom", governed: false, done: 1, total: 7, next: NEXT,
  steps: Array.from({ length: 7 }, (_, i) => ({ n: i + 1, key: `s${i}`, label: `Step ${i + 1}`, state: i ? "todo" : "done", who: "Org Admin" })), ...o });
const none = { items: [], next_cursor: null };
beforeEach(() => {
  current.role = "org_admin";
  companies.mockResolvedValue({ items: [row(1), row(2)] });
  svc.listLegalEntities.mockResolvedValue({ items: [ent()], next_cursor: null });
  svc.listRegistrations.mockResolvedValue(none);
  svc.listActivations.mockResolvedValue(none);
  svc.listRegimeChanges.mockResolvedValue(none);
  svc.getRegimeEligibility.mockResolvedValue({ would_qualify: false, unmet_conditions: ["No active registration"], effective_activations: [] });
  svc.listPeople.mockResolvedValue(none);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Tax overview status block", () => {
  it("shows each company's place in the steps of Set up a country; an Org Admin's next step is a button to that step (item 300)", async () => {
    render(<MemoryRouter><TaxSetupStatus /></MemoryRouter>);
    expect(await screen.findByText("Tax status and setup")).toBeInTheDocument();
    expect(await screen.findByText("1 of 7 steps done")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: /Setup steps for/ })).getAllByRole("listitem").map((li) => li.getAttribute("data-state"))).toEqual(["done", "next", "todo", "todo", "todo", "todo", "todo"]);
    expect(screen.getByRole("link", { name: "Add registration" })).toHaveAttribute("href", "/billing/tax/governance/country-setup?country=GB&entity=1&step=registration");
    expect(screen.getByRole("link", { name: "Open Governed tax" })).toHaveAttribute("href", "/billing/tax/governance/overview");
    expect(screen.queryByTestId("tax-waiting-for-you")).toBeNull();
  });

  it("a Finance Approver reads what waits for them, and whose the next step is, with no button for it", async () => {
    current.role = "finance_approver";
    companies.mockResolvedValue({ items: [row(1, { next: { ...NEXT, mine: false, waits_for: "Olive Admin (Org Admin)" } })] });
    listApprovals.mockResolvedValue({ items: [{ can_decide: true }, { can_decide: true }, { can_decide: false }] });
    render(<MemoryRouter><TaxSetupStatus /></MemoryRouter>);
    expect(await screen.findByTestId("tax-waiting-for-you")).toHaveTextContent("Waiting for you: 2 tax requests");
    expect(listApprovals).toHaveBeenCalledWith({ tab: "tax" });
    expect(await screen.findByTestId("next-1")).toHaveTextContent("Next: Add the tax registration. Waiting for Olive Admin (Org Admin).");
    expect(screen.queryByRole("link", { name: "Add registration" })).toBeNull();
  });

  it("the regime is a flat chip: no border, no icon and no control", async () => {
    render(<MemoryRouter><TaxSetupStatus /></MemoryRouter>);
    const chip = await screen.findByTestId("regime-chip");
    expect(chip).toHaveTextContent(/^Legacy manual$/);
    expect(chip.className).not.toMatch(/border|rounded-full/);
    expect(chip.querySelector("svg, input")).toBeNull();
  });

  it("a country that is not offered has no steps; steps that can't be read can be tried again", async () => {
    companies.mockRejectedValueOnce(new Error("down")).mockResolvedValue({ items: [row(1, { steps: null, next: null, country_name: "France" })] });
    render(<MemoryRouter><TaxSetupStatus /></MemoryRouter>);
    expect(await screen.findByRole("alert")).toHaveTextContent("The setup steps could not be loaded.");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(/France can't be set up here yet/)).toBeInTheDocument();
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
