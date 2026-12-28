import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { current, svc, approver } = vi.hoisted(() => ({
  approver: { status: vi.fn() },
  current: { user: { id: 1, role: "org_admin", organization_id: 5 } },
  svc: { listLegalEntities: vi.fn(), getRegimeEligibility: vi.fn(), listPeople: vi.fn(), listRegistrations: vi.fn(), listActivations: vi.fn(), listRegimeChanges: vi.fn(), getFailedCalculationsReport: vi.fn(), getHeldInvoicesReport: vi.fn(), getLiabilityReport: vi.fn(), listFinanceApprovals: vi.fn() },
}));
vi.mock("../../service/userManagementService", async (importOriginal) => ({ ...(await importOriginal()), getApproverStatus: (...a) => approver.status(...a) }));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("./governanceService", async (importOriginal) => ({ ...(await importOriginal()), ...Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])) }));

import { axe } from "../../test/a11y";
import TaxGovernancePage from "./TaxGovernancePage";
import { entityHeading, entityIncomplete, entityTitle } from "./EntityScreens";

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
  svc.listRegistrations.mockResolvedValue({ items: [], next_cursor: null });
  svc.listActivations.mockResolvedValue({ items: [], next_cursor: null });
  svc.listRegimeChanges.mockResolvedValue({ items: [], next_cursor: null });
  svc.getFailedCalculationsReport.mockResolvedValue({ total: 0, by_reason: [] });
  svc.getHeldInvoicesReport.mockResolvedValue({ total: 0, by_seller: [] });
  svc.getLiabilityReport.mockResolvedValue({ rows: [], by_currency: {} });
  svc.listFinanceApprovals.mockResolvedValue({ items: [] });
  approver.status.mockResolvedValue(null);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Tax governance header and tabs", () => {
  it("has the Tax overview heading and subtitle", async () => {
    mount("overview");
    expect(await screen.findByRole("heading", { level: 1, name: "Tax overview" })).toBeInTheDocument();
    expect(screen.getByText("See how tax works for each of your companies, and what to do next.")).toBeInTheDocument();
  });

  it("moves the routing text into a How tax works panel that opens from the button and closes with Escape, returning focus", async () => {
    mount("overview");
    await screen.findByText("Acme Ltd");
    expect(screen.queryByText(/Tax activations are approved by Zoiko\. Other proposals are approved by your Finance Approver, or, if you have none, by another Org Admin/)).toBeNull();
    const button = screen.getByRole("button", { name: "How tax works" });
    button.focus();
    fireEvent.click(button);
    const dialog = await screen.findByRole("dialog", { name: "How tax works" });
    expect(within(dialog).getByText(/Tax activations are approved by Zoiko\. Other proposals are approved by your Finance Approver, or, if you have none, by another Org Admin/)).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(button).toHaveFocus());
  });

  it("shows one underline tab per group (Overview, Setup, Activity, Reports, Advanced) and no Approvals tab", async () => {
    mount("overview");
    await screen.findByText("Acme Ltd");
    const nav = screen.getByRole("navigation", { name: "Tax governance sections" });
    expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual(["Overview", "Setup", "Activity", "Reports", "Advanced"]);
    expect(within(nav).getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
    expect(screen.queryByRole("link", { name: "Approvals" })).toBeNull();
    expect(screen.queryByText("Finance Approver queue")).toBeNull();
  });

  // every old address still renders, marks its group tab and its sub-item as the current page
  it.each([
    ["entities", "Setup", "Legal entities"], ["registrations", "Setup", "Registrations"], ["classification", "Setup", "Product classification"],
    ["customers", "Setup", "Customer tax evidence"], ["rates", "Setup", "Reference rates"], ["mfa", "Setup", "MFA"],
    ["review", "Activity", "Review items"], ["remediation", "Activity", "Remediation"], ["activations", "Activity", "Activations"],
    ["reports", "Reports", "Reports"], ["liabilities", "Reports", "Tax liabilities"], ["rule-history", "Reports", "Rule history"], ["india-evidence", "Reports", "India evidence"],
    ["shadow", "Advanced", "Shadow compare"], ["retro", "Advanced", "Retroactive analysis"], ["regime", "Advanced", "Regime"],
  ])("/%s marks the %s tab and the %s item", async (section, group, label) => {
    mount(section);
    const nav = await screen.findByRole("navigation", { name: "Tax governance sections" });
    expect(within(nav).getByRole("link", { name: group })).toHaveAttribute("aria-current", "page");
    const sub = screen.getByRole("navigation", { name: `${group} pages` });
    expect(within(sub).getByRole("link", { name: label })).toHaveAttribute("aria-current", "page");
    expect(within(sub).getAllByRole("link").filter((a) => a.getAttribute("aria-current") === "page")).toHaveLength(1);
  });

  it("the old approvals route goes to the Approvals page", async () => {
    mount("approvals");
    expect(await screen.findByText("approvals inbox")).toBeInTheDocument();
  });

  it("provider and governed-only pages show in the Setup list only when an entity is governed", async () => {
    mount("entities");
    await screen.findByText("Legal entities", { selector: "a" });
    await waitFor(() => expect(svc.listLegalEntities).toHaveBeenCalled());
    expect(screen.queryByRole("link", { name: "Provider connections" })).toBeNull();
    cleanup();
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ tax_regime: "GOVERNED" })], next_cursor: null });
    mount("entities");
    expect(await screen.findByRole("link", { name: "Provider connections" })).toBeInTheDocument();
    cleanup();
    mount("review");
    expect(await screen.findByRole("link", { name: "Failed calculations" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Provider transactions" })).toBeInTheDocument();
  });

  it("the API sends the regime as the enum value (\"governed\"): governed-only pages show for it too", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ tax_regime: "governed" })], next_cursor: null });
    mount("entities");
    expect(await screen.findByRole("link", { name: "Provider connections" })).toBeInTheDocument();
  });
});

describe("Overview company cards", () => {
  it("shows the regime pill: Manual tax for legacy, Governed tax for governed (either case)", async () => {
    mount("overview");
    expect(await screen.findByTestId("regime-pill")).toHaveTextContent("Manual tax");
    cleanup();
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ tax_regime: "governed" })], next_cursor: null });
    mount("overview");
    expect(await screen.findByTestId("regime-pill")).toHaveTextContent("Governed tax");
    cleanup();
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ tax_regime: "GOVERNED" })], next_cursor: null });
    mount("overview");
    expect(await screen.findByTestId("regime-pill")).toHaveTextContent("Governed tax");
  });

  it("the one primary button is the action of the first step that is not done", async () => {
    mount("overview");
    const card = await screen.findByTestId("company-1");
    expect(await within(card).findByRole("link", { name: /Add registration/ })).toHaveAttribute("href", "/billing/tax/governance/registrations");
    expect(within(card).getAllByRole("link")).toHaveLength(1);
    cleanup();
    svc.listRegistrations.mockResolvedValue({ items: [{ id: 1, status: "ACTIVE" }], next_cursor: null });
    mount("overview");
    const card2 = await screen.findByTestId("company-1");
    expect(await within(card2).findByRole("link", { name: /Request activation/ })).toBeInTheDocument();
  });

  it("an unreadable step is shown as Couldn't check, not as to do", async () => {
    svc.listRegistrations.mockRejectedValue(new Error("boom"));
    mount("overview");
    const card = await screen.findByTestId("company-1");
    await waitFor(() => expect(within(card).getByText("Couldn't check")).toBeInTheDocument());
  });

  it("shows the empty state with an Add a company link when there are no companies", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [], next_cursor: null });
    mount("overview");
    expect(await screen.findByText("No companies yet")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Add a company" }).every((a) => a.getAttribute("href") === "/billing/tax/governance/entities")).toBe(true);
  });
});

describe("Step track logic", () => {
  it("normal first-time flow: step 1 Done, step 2 is your turn, the rest are to do, none Done after a gap", async () => {
    mount("overview");
    const card = await screen.findByTestId("company-1");
    const track = await within(card).findByRole("list", { name: /Setup steps for Acme Ltd/ });
    const states = within(track).getAllByRole("listitem").map((li) => li.getAttribute("data-state"));
    expect(states).toEqual(["done", "next", "todo", "todo", "todo"]);
    expect(within(card).getByText("Your turn")).toBeInTheDocument();
    expect(within(card).queryByTestId("pending-1")).toBeNull();
  });

  it("a later step is never Done after an earlier one that is not (an approved activation without a registration)", async () => {
    svc.listActivations.mockResolvedValue({ items: [{ id: 1, status: "APPROVED" }], next_cursor: null });
    mount("overview");
    const card = await screen.findByTestId("company-1");
    const track = await within(card).findByRole("list", { name: /Setup steps for Acme Ltd/ });
    const states = within(track).getAllByRole("listitem").map((li) => li.getAttribute("data-state"));
    expect(states.indexOf("done", states.findIndex((x) => x !== "done"))).toBe(-1);
  });

  it("already governed with a new activation waiting: all five steps Done and a separate notice with View request", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ tax_regime: "governed" })], next_cursor: null });
    svc.listActivations.mockResolvedValue({ items: [{ id: 9, status: "PROPOSED" }], next_cursor: null });
    mount("overview");
    const card = await screen.findByTestId("company-1");
    const notice = await within(card).findByTestId("pending-1");
    expect(notice).toHaveTextContent("Governed tax is on · a new change is waiting for Zoiko");
    expect(within(notice).getByRole("link", { name: /View request/ })).toHaveAttribute("href", "/billing/tax/governance/activations");
    const track = within(card).getByRole("list", { name: /Setup steps for Acme Ltd/ });
    const states = within(track).getAllByRole("listitem").map((li) => li.getAttribute("data-state"));
    expect(states).toEqual(["done", "done", "done", "done", "done"]);
  });

  it("already governed with a regime change waiting: the notice points at the Regime page", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ tax_regime: "GOVERNED" })], next_cursor: null });
    svc.listRegimeChanges.mockResolvedValue({ items: [{ id: 3, status: "PROPOSED" }], next_cursor: null });
    mount("overview");
    const notice = await screen.findByTestId("pending-1");
    expect(within(notice).getByRole("link", { name: /View request/ })).toHaveAttribute("href", `/billing/tax/governance/regime?entity=${ent().id}`);
    // The amber notice already says governed tax is on: no second "Governed tax is on for this company." line under it.
    const card = screen.getByTestId("company-1");
    await waitFor(() => expect(within(card).getAllByText(/Governed tax is on/)).toHaveLength(1));
    expect(within(card).queryByText("Governed tax is on for this company.")).toBeNull();
  });

  it("governed with nothing waiting: five Done and no notice", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ tax_regime: "governed" })], next_cursor: null });
    mount("overview");
    const card = await screen.findByTestId("company-1");
    await waitFor(() => expect(within(card).getByText("Governed tax is on for this company.")).toBeInTheDocument());
    expect(within(card).queryByTestId("pending-1")).toBeNull();
  });
});

describe("Overview KPI strip", () => {
  it("shows Companies on governed tax, Held invoices, Open exceptions and Tax collected", async () => {
    svc.getFailedCalculationsReport.mockResolvedValue({ total: 3, by_reason: [] });
    svc.getHeldInvoicesReport.mockResolvedValue({ total: 4, by_seller: [{ seller_entity_id: 1, seller: "Acme Ltd", count: 4 }] });
    svc.getLiabilityReport.mockResolvedValue({ rows: [], by_currency: { GBP: { tax_collected: "120.50", tax_credited: "0", net_liability: "120.50" } } });
    mount("overview");
    const strip = await screen.findByTestId("kpi-strip");
    expect(within(strip).getByText("0 of 1")).toBeInTheDocument();
    expect(await within(strip).findByText("3")).toBeInTheDocument();
    expect(await within(strip).findByText("£120.50")).toBeInTheDocument();
    const held = within(strip).getByTestId("kpi-held");
    expect(within(held).getByText("Held invoices")).toBeInTheDocument();
    expect(await within(held).findByText("4")).toBeInTheDocument();
    expect(within(held).getByText("Draft invoices waiting for tax to be determined")).toBeInTheDocument();
  });

  it("hides the two report cards for a role that cannot read tax reports", async () => {
    current.user = { id: 2, role: "auditor", organization_id: 5 };
    mount("overview");
    const strip = await screen.findByTestId("kpi-strip");
    expect(within(strip).getByText("Companies on governed tax")).toBeInTheDocument();
    expect(within(strip).queryByText("Open exceptions")).toBeNull();
    expect(within(strip).queryByText("Tax collected this month")).toBeNull();
    expect(within(strip).queryByText("Held invoices")).toBeNull();
    expect(svc.getHeldInvoicesReport).not.toHaveBeenCalled();
    expect(svc.getFailedCalculationsReport).not.toHaveBeenCalled();
    current.user = { id: 1, role: "org_admin", organization_id: 5 };
  });

  it("one failed card shows Couldn't load with Retry and the rest of the page still shows", async () => {
    svc.getFailedCalculationsReport.mockRejectedValueOnce(new Error("down")).mockResolvedValue({ total: 2, by_reason: [] });
    mount("overview");
    const card = await screen.findByTestId("kpi-exceptions");
    await waitFor(() => expect(within(card).getByText(/Couldn't load/)).toBeInTheDocument());
    expect(await screen.findByText("Acme Ltd")).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: /Retry/ }));
    expect(await within(card).findByText("2")).toBeInTheDocument();
  });
});

describe("Overview side column", () => {
  it("says you're all caught up when nothing needs attention", async () => {
    current.user = { id: 1, role: "org_admin", organization_id: 5 };
    mount("overview");
    expect(await screen.findByText("You're all caught up")).toBeInTheDocument();
  });

  it("Who approves what shows for an Org Admin even when the organization has a Finance Approver (no server message)", async () => {
    approver.status.mockResolvedValue({ approval_situation: "finance_approver", message: null });
    mount("overview");
    expect(await screen.findByTestId("approver-message")).toHaveTextContent("A Finance Approver decides credit notes, refunds, write-offs, debit notes and tax adjustments.");
  });

  it("lists what needs attention with links to the existing screens, and shows the server's approver message", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ legal_name: "NA" })], next_cursor: null });
    svc.getFailedCalculationsReport.mockResolvedValue({ total: 2, by_reason: [] });
    svc.listFinanceApprovals.mockResolvedValue({ items: [{ id: 1 }] });
    approver.status.mockResolvedValue({ message: "Approvals go to your Org Admins." });
    mount("overview");
    expect(await screen.findByRole("link", { name: /1 company needs details completed/ })).toHaveAttribute("href", "/billing/tax/governance/entities");
    expect(await screen.findByRole("link", { name: /2 open exceptions/ })).toHaveAttribute("href", "/billing/tax/exceptions");
    expect(await screen.findByRole("link", { name: /1 change waiting for approval/ })).toHaveAttribute("href", "/billing/approvals");
    expect(await screen.findByTestId("approver-message")).toHaveTextContent("Approvals go to your Org Admins.");
  });
});

describe("Overview seller entity title", () => {
  it("shows the plain legal name once with a Default pill; no country in the name; no missing-details badge", async () => {
    mount("overview");
    expect(await screen.findByText("Acme Ltd")).toBeInTheDocument();
    expect(screen.getByTestId("default-pill")).toHaveTextContent("Default");
    expect(screen.queryByText(/\(GB\)|\(default\)/)).toBeNull();         // the plain name once: no country, no "(default)"
    expect(screen.queryByText("Details missing")).toBeNull();
    expect(screen.queryByRole("link", { name: "Complete details" })).toBeNull();
  });

  it("an incomplete default entity is 'Primary entity' with a Default pill, a Details missing badge and a Complete details button; the name is not a link", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ legal_name: "NA", country_code: "NA" })], next_cursor: null });
    mount("overview");
    expect(await screen.findByText("Primary entity")).toBeInTheDocument();
    expect(screen.getByTestId("default-pill")).toBeInTheDocument();
    expect(screen.getByText("Details missing")).toBeInTheDocument();
    const button = await screen.findByRole("link", { name: "Complete details" });
    expect(button).toHaveAttribute("href", "/billing/tax/governance/entities");
    expect(screen.getByText("Primary entity").closest("a")).toBeNull();
    expect(screen.queryByText(/NA \(/)).toBeNull();
  });

  it("an incomplete entity that is not the default shows its code, not the placeholder", () => {
    expect(entityHeading(ent({ legal_name: "NA", country_code: "NA", is_default: false, entity_code: "EU1" }))).toBe("EU1");
    expect(entityHeading(ent({ legal_name: "Real Ltd", country_code: "", is_default: true }))).toBe("Real Ltd (default)");
  });

  it("completeness rules", () => {
    expect(entityIncomplete(ent())).toBe(false);
    expect(entityIncomplete(ent({ legal_name: "N/A" }))).toBe(true);
    expect(entityIncomplete(ent({ legal_name: "" }))).toBe(true);
    expect(entityIncomplete(ent({ country_code: "" }))).toBe(true);
    expect(entityTitle(ent({ country_code: "in" }))).toBe("Acme Ltd (IN)");
  });
});

const WCAG = { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] }, rules: { "color-contrast": { enabled: false } } };

describe("axe (WCAG 2.2 AA, what jsdom can check)", () => {
  it("the redesigned Overview with an incomplete company, the KPI strip and the side column", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ legal_name: "NA", country_code: "NA" }), ent({ id: 2, entity_code: "EU", legal_name: "Beta GmbH", country_code: "DE", is_default: false, tax_regime: "governed" })], next_cursor: null });
    svc.getFailedCalculationsReport.mockResolvedValue({ total: 2, by_reason: [] });
    const { container } = mount("overview");
    await screen.findByTestId("company-2");
    await waitFor(() => expect(screen.getAllByText(/steps done/).length).toBeGreaterThan(0));
    expect(await axe(container, WCAG)).toHaveNoViolations();
  });

  it("a sub-page with the tab bar and secondary list, and the open How tax works panel", async () => {
    const { container } = mount("entities");
    await screen.findByRole("navigation", { name: "Setup pages" });
    expect(await axe(container, WCAG)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "How tax works" }));
    const dialog = await screen.findByRole("dialog");
    expect(await axe(dialog, WCAG)).toHaveNoViolations();
  });
});

describe("Overview polish (23 Dec 2026)", () => {
  it("the legacy manual paragraph is not in the companies list; a tooltip next to the Manual tax pill carries it", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ tax_regime: "LEGACY_MANUAL" })], next_cursor: null });
    mount("overview");
    await screen.findByTestId("regime-pill");
    expect(screen.queryByText(/Legacy manual tax:/)).toBeNull();
    const info = screen.getByTestId("manual-tax-info");
    expect(screen.queryByTestId("manual-tax-tip")).toBeNull();
    fireEvent.focus(info);
    expect(screen.getByTestId("manual-tax-tip")).toHaveTextContent(/Legacy manual tax: invoices keep using your Tax Rates settings exactly as today/);
    fireEvent.keyDown(info, { key: "Escape" });
    expect(screen.queryByTestId("manual-tax-tip")).toBeNull();
  });

  it("Who approves what is one short line with a Details link to the Approvals setup card", async () => {
    approver.status.mockResolvedValue({ message: "You're the only admin: you approve your own credit notes. Tax activations are approved by Zoiko." });
    mount("overview");
    expect(await screen.findByTestId("approver-message")).toHaveTextContent(/^You're the only admin: you approve your own credit notes\.$/);
    expect(screen.getByTestId("approver-details")).toHaveAttribute("href", "/billing/approvals#approval-setup");
  });

  it("each attention row names the exact fix", async () => {
    svc.listLegalEntities.mockResolvedValue({ items: [ent({ legal_name: "NA" })], next_cursor: null });
    svc.getFailedCalculationsReport.mockResolvedValue({ total: 2, by_reason: [] });
    svc.listFinanceApprovals.mockResolvedValue({ items: [{ id: 1 }] });
    mount("overview");
    expect(await screen.findByRole("link", { name: /1 company needs details completed.*Complete details/ })).toHaveAttribute("href", "/billing/tax/governance/entities");
    expect(await screen.findByRole("link", { name: /2 open exceptions.*Review exceptions/ })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /1 change waiting for approval.*Review approvals/ })).toHaveAttribute("href", "/billing/approvals");
  });
});
