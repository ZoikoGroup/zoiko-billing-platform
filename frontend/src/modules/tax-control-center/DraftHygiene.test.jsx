import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { axe } from "../../test/a11y";

// 28 Dec 2026, items 46 to 50: one open tax-code set, withdrawing a draft, plain class names, evidence references that say
// something, and an inbox where nothing is approved from the list.

vi.setConfig({ testTimeout: 20000 });

const { svc, current } = vi.hoisted(() => ({
  current: { user: null },
  svc: Object.fromEntries(["listTaxCodeSets", "taxCodeSetAction", "listMarketAvailability", "availabilityAction", "draftAvailability",
    "getClassSupport", "listStagedRates", "getStagedRateComparison", "stagedRateAction", "listRulePacks", "getRulePackCatalogue",
    "rulePackAction", "listSourceRevisions", "listApprovalsInbox", "approveInboxItem", "listJurisdictions", "listTaxTypes",
    "listTaxPeople", "getRegression", "getRetroPreview", "listRollbackCandidates"].map((k) => [k, vi.fn()])),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("../../service/mfaSettings", () => ({
  useMfaSettings: () => ({ tenantEnabled: false, staffRequired: false, loaded: true }), loadMfaSettings: vi.fn(), resetMfaSettings: vi.fn(),
}));
vi.mock("./taxRegistryService", async (importOriginal) => ({
  ...(await importOriginal()),
  ...Object.fromEntries(Object.keys(svc).map((k) => [k, (...args) => svc[k](...args)])),
}));
vi.mock("./rulePackReviewService", () => ({
  getRuleComments: () => Promise.resolve({ items: [], rules: [], commentable: false }), addRuleComment: vi.fn(),
  getPackFixtures: () => Promise.resolve({ fixtures: [], decisions: [] }), decideFixture: vi.fn(), signAllFixtures: vi.fn(),
  getRulePackChecklist: () => Promise.resolve({ code_version: "3", fixtures: { total: 0, signed: 0, rejected: 0, pending: 0 },
    regression_current: true, regression_problem: null, items: [] }),
}));

import TaxControlCenterPage from "./TaxControlCenterPage";
import { GATES, evidenceProblem, gateProblems } from "./gates";
import { resetPeopleCache } from "./shared";

const REVIEWER = { id: 9, role: "super_admin", platform_role: "tax_reviewer" };
const PUBLISHER = { id: 7, role: "super_admin", platform_role: "tax_publisher" };
const page = (items) => Promise.resolve({ items, next_cursor: null });
const WHY = "Drafted by mistake, use v1";

const code = (name, over = {}) => ({ id: name, code: name, name: `${name} label`, description: null, parent_code: null, supply_category: "DIGITAL",
  registry_product_scope: "GENERAL", ...over });
const setOf = (over = {}) => ({ id: 2, code: "ZB-TC", version: 2, notes: null, status: "PENDING_REVIEW", validation_errors: null,
  created_by_user_id: 9, maker_user_id: null, submitted_at: null, created_at: "2026-12-28T10:00:00Z", codes: [code("SVC-STD")], ...over });
const LIVE = setOf({ id: 1, version: 1, status: "ACTIVE", codes: [code("DIG-STD")], published_at: "2026-12-28T09:00:00Z" });
const market = (over = {}) => ({ id: 3, jurisdiction_id: 1, tax_type_id: 2, jurisdiction_code: "GB", tax_type: "VAT", transaction_class: "B2C_DIGITAL",
  mode: "NATIVE_RULEPACK_APPROVED", status: "PENDING_REVIEW", gates: {}, notes: null, created_by_user_id: 9, submitted_at: null,
  created_at: "2026-12-28T10:00:00Z", ...over });
const packOf = (over = {}) => ({ id: 5, code: "GB-VAT-DOMESTIC-SERVICES", version: "3", status: "PENDING_REVIEW", integrity: null,
  markets: [{ jurisdiction_code: "GB", tax_type: "VAT" }], required_facts: [], rounding_rule: "PER_LINE", rounding_mode: "HALF_UP",
  source_dependencies: [], golden_test_report: { suite: "g", commit: "abc1234", passed: 11, failed: 0 }, created_by_user_id: 9,
  submitted_at: null, created_at: "2026-12-28T10:00:00Z", code_hash: "a".repeat(64), ...over });
const WITHDRAWAL = { by: "Rae Reviewer (rae@zoiko.example)", at: "2026-12-28T11:00:00Z", reason: WHY };

const show = (section, user = REVIEWER) => {
  current.user = user;
  return render(
    <MemoryRouter initialEntries={[`/super-admin/tax/${section}`]}>
      <Routes><Route path="/super-admin/tax/:section" element={<TaxControlCenterPage />} /></Routes>
    </MemoryRouter>,
  );
};
const type = (el, value) => fireEvent.change(el, { target: { value } });
const click = (scope, name) => fireEvent.click(scope.getByRole("button", { name }));

beforeEach(() => {
  Object.values(svc).forEach((fn) => { fn.mockReset(); fn.mockImplementation(() => page([])); });
  svc.listJurisdictions.mockImplementation(() => page([{ id: 1, code: "GB", name: "United Kingdom" }]));
  svc.listTaxTypes.mockImplementation(() => page([{ id: 2, code: "VAT", name: "Value added tax" }]));
  svc.getClassSupport.mockResolvedValue({ rule_packs: [], supply_category: "SERVICES", has_published_code: false });
  svc.getRegression.mockResolvedValue({ report: null, current_problem: null });
  svc.getRetroPreview.mockResolvedValue({ retroactive: false, preview: null, current_problem: null });
  resetPeopleCache();
});
afterEach(cleanup);

describe("one open tax-code set (item 46)", () => {
  it("disables a second draft, says why and opens the set that is still open", async () => {
    svc.listTaxCodeSets.mockImplementation(() => page([setOf({ id: 1, version: 1, status: "IN_APPROVAL", codes: [code("DIG-STD")] })]));
    const { container } = show("tax-codes");
    const why = await screen.findByTestId("set-still-open");
    expect(why).toHaveTextContent("ZB-TC v1 is still open: add codes to it, or wait until it is published or rejected.");
    const draft = screen.getByRole("button", { name: "Draft tax-code set" });
    expect(draft).toBeDisabled();
    expect(draft).toHaveAttribute("aria-describedby", why.id);
    expect(await axe(container)).toHaveNoViolations();
    click(within(why), "Go to ZB-TC v1");
    expect(await screen.findByRole("dialog", { name: "Tax-code set ZB-TC v1" })).toHaveTextContent("First version: nothing published yet.");
  });

  it.each(["ACTIVE", "SUPERSEDED", "REJECTED", "WITHDRAWN"])("a set that is %s does not block a draft", async (status) => {
    svc.listTaxCodeSets.mockImplementation(() => page([setOf({ status })]));
    show("tax-codes");
    await waitFor(() => expect(screen.getByRole("button", { name: "Draft tax-code set" })).toBeEnabled());
    expect(screen.queryByTestId("set-still-open")).not.toBeInTheDocument();
  });

  it("compares with the published set and warns in red, also in Approve and Publish, when a code is removed", async () => {
    const row = setOf({ status: "APPROVED", maker_user_id: 9, submitted_at: "2026-12-28T10:30:00Z" });
    svc.listTaxCodeSets.mockImplementation(() => page([LIVE, row]));
    show("tax-codes", PUBLISHER);
    fireEvent.click(await screen.findByRole("button", { name: "Open ZB-TC v2" }));
    const panel = await screen.findByRole("dialog", { name: "Tax-code set ZB-TC v2" });
    expect(within(panel).getByTestId("code-changes")).toHaveTextContent("Compared with the published version (v1)Added: SVC-STD · Changed: none · Removed: DIG-STD");
    expect(within(panel).getByTestId("removed-warning")).toHaveTextContent("Removes DIG-STD.");
    click(within(panel), "Publish");
    const ask = await screen.findByRole("dialog", { name: "Publish this tax-code set" });
    expect(within(ask).getByTestId("removed-warning").className).toContain("red");
    expect(svc.taxCodeSetAction).not.toHaveBeenCalled();
  });
});

describe("withdraw a draft (item 47)", () => {
  const cases = [
    ["tax-codes", "listTaxCodeSets", "taxCodeSetAction", setOf(), "Open ZB-TC v2", "tax-code set"],
    ["availability", "listMarketAvailability", "availabilityAction", market({ id: 2 }), "Open #2", "availability version"],
    ["rates", "listStagedRates", "stagedRateAction", { id: 2, status: "PENDING_REVIEW", tax_code: "STANDARD", country_code: "GB", component_id: 1,
      origin: "MANUAL", created_by_user_id: 9, created_at: "2026-12-28T10:00:00Z" }, "Open GB STANDARD #2", "staged rate"],
    ["rule-packs", "listRulePacks", "rulePackAction", packOf({ id: 2 }), "Open #2", "rule pack version"],
  ];
  it.each(cases)("%s: asks for a reason of 10 characters and sends it", async (section, list, action, row, openName, noun) => {
    svc[list].mockImplementation(() => page([row]));
    svc.getRulePackCatalogue.mockResolvedValue({ items: [] });
    svc.getStagedRateComparison.mockResolvedValue({ staged: { ...row, status: "WITHDRAWN", withdrawal: WITHDRAWAL } });
    svc[action].mockResolvedValue({ ...row, status: "WITHDRAWN", withdrawal: WITHDRAWAL });
    show(section);
    fireEvent.click(await screen.findByRole("button", { name: openName }));
    fireEvent.click(await screen.findByRole("button", { name: "Withdraw draft" }));
    const ask = await screen.findByRole("dialog", { name: `Withdraw this ${noun}` });
    type(within(ask).getByLabelText(/^Reason/), "oops");
    click(within(ask), "Withdraw draft");
    expect(await within(ask).findByText("Enter a reason of at least 10 characters.")).toBeInTheDocument();
    expect(svc[action]).not.toHaveBeenCalled();
    type(within(ask).getByLabelText(/^Reason/), WHY);
    click(within(ask), "Withdraw draft");
    await waitFor(() => expect(svc[action]).toHaveBeenCalledWith(2, "withdraw", { reason: WHY }));
    const note = await screen.findByTestId("withdrawn-note");
    expect(note).toHaveTextContent("Withdrawn by Rae Reviewer (rae@zoiko.example)");
    expect(note).toHaveTextContent(`Reason: ${WHY}`);
    await waitFor(() => expect(screen.queryByRole("button", { name: /^(Withdraw draft|Validate|Submit for approval|Amend|Add code)$/ })).not.toBeInTheDocument());
  });

  it.each(["IN_APPROVAL", "APPROVED", "ACTIVE", "REJECTED"])("is not offered when a set is %s", async (status) => {
    svc.listTaxCodeSets.mockImplementation(() => page([setOf({ status, submitted_at: "2026-12-28T10:30:00Z" })]));
    show("tax-codes");
    fireEvent.click(await screen.findByRole("button", { name: "Open ZB-TC v2" }));
    await screen.findByRole("dialog", { name: "Tax-code set ZB-TC v2" });
    expect(screen.queryByRole("button", { name: "Withdraw draft" })).not.toBeInTheDocument();
  });

  it("is offered to the person who drafted it, not to another Tax Publisher", async () => {
    svc.listMarketAvailability.mockImplementation(() => page([market({ id: 2, created_by_user_id: 7 }), market({ id: 4 })]));
    show("availability", PUBLISHER);
    fireEvent.click(await screen.findByRole("button", { name: "Open #2" }));
    expect(await screen.findByRole("button", { name: "Withdraw draft" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Close/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Open #4" }));
    await screen.findByRole("dialog", { name: "GB VAT · Digital services to consumers (#4)" });
    expect(screen.queryByRole("button", { name: "Withdraw draft" })).not.toBeInTheDocument();
  });

  it("hides withdrawn versions until Show withdrawn is ticked", async () => {
    svc.listTaxCodeSets.mockImplementation(() => page([LIVE, setOf({ status: "WITHDRAWN", withdrawal: WITHDRAWAL })]));
    show("tax-codes");
    await screen.findByRole("button", { name: "Open ZB-TC v1" });
    expect(screen.queryByRole("button", { name: "Open ZB-TC v2" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Show withdrawn"));
    expect(screen.getByRole("button", { name: "Open ZB-TC v2" })).toBeInTheDocument();
    cleanup();
    for (const [section, list] of [["availability", "listMarketAvailability"], ["rates", "listStagedRates"], ["rule-packs", "listRulePacks"]]) {
      svc.getRulePackCatalogue.mockResolvedValue({ items: [] });
      show(section);
      await waitFor(() => expect(svc[list]).toHaveBeenLastCalledWith(expect.objectContaining({ includeWithdrawn: false })));
      fireEvent.click(await screen.findByLabelText("Show withdrawn"));
      await waitFor(() => expect(svc[list]).toHaveBeenLastCalledWith(expect.objectContaining({ includeWithdrawn: true })));
      cleanup();
    }
  });
});

async function openForm() {
  show("availability");
  fireEvent.click(await screen.findByRole("button", { name: "Draft availability" }));
  const form = await screen.findByRole("dialog", { name: "Draft market availability" });
  await within(form).findByRole("option", { name: "GB — United Kingdom" });
  await within(form).findByRole("option", { name: "VAT — Value added tax" });
  type(within(form).getByLabelText(/^Jurisdiction/), "1");
  type(within(form).getByLabelText(/^Tax type/), "2");
  return form;
}

describe("plain transaction classes (item 48)", () => {
  it("shows the tenant wizard's names with the code beside them in the list and the panel", async () => {
    svc.listMarketAvailability.mockImplementation(() => page([market(), market({ id: 2, transaction_class: "B2C_SERVICES" })]));
    show("availability");
    const table = await screen.findByRole("table", { name: "Market availability versions" });
    expect(within(table).getByRole("cell", { name: "Digital services (such as software or SaaS) to consumers B2C_DIGITAL" })).toBeInTheDocument();
    expect(within(table).getByRole("cell", { name: "Services to consumers B2C_SERVICES" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open #3" }));
    const panel = await screen.findByRole("dialog", { name: "GB VAT · Digital services to consumers (#3)" });
    expect(within(panel).getByText("B2C_DIGITAL").parentElement).toHaveTextContent("Digital services (such as software or SaaS) to consumers");
  });

  it("names the active rule pack that covers the class, and warns without blocking when no tax code fits", async () => {
    svc.getClassSupport.mockImplementation(({ transactionClass }) => Promise.resolve(transactionClass === "b2c_services"
      ? { rule_packs: [{ id: 5, code: "GB-VAT-DOMESTIC-SERVICES", version: "3", status: "ACTIVE" }], supply_category: "SERVICES", has_published_code: false }
      : { rule_packs: [], supply_category: "DIGITAL", has_published_code: true }));
    svc.draftAvailability.mockResolvedValue(market({ id: 8 }));
    const form = await openForm();
    const cls = within(form).getByLabelText(/^Transaction class/);
    expect(within(cls).getAllByRole("option").map((o) => o.textContent)).toContain("Digital services (such as software or SaaS) to businesses");
    type(cls, "B2C_SERVICES");
    expect(await within(form).findByText("Rule pack: GB-VAT-DOMESTIC-SERVICES v3 (Active) covers this class")).toBeInTheDocument();
    expect(within(form).getByTestId("no-tax-code")).toHaveTextContent("No published tax code for Services yet; tenants won't be able to map products.");
    expect(svc.getClassSupport).toHaveBeenLastCalledWith({ jurisdictionId: 1, taxTypeId: 2, transactionClass: "b2c_services" });
    click(within(form), "Save draft");
    await waitFor(() => expect(svc.draftAvailability).toHaveBeenCalledWith(expect.objectContaining({ transaction_class: "b2c_services" })));
  });

  it("says when no active pack covers the class", async () => {
    const form = await openForm();
    type(within(form).getByLabelText(/^Transaction class/), "B2B_GOODS");
    expect(await within(form).findByText("No active rule pack covers this class")).toBeInTheDocument();
  });
});

describe("evidence references (item 49)", () => {
  const gate = GATES[0];
  it.each([
    ["", "Passed needs an evidence reference."], ["UK-11", "The evidence reference must be at least 6 characters."],
    ["Legal authority and usage rights", "repeats the gate's name"], ["LEGAL AUTHORITY", "repeats the gate's name"],
    ["GB-LEG: VATA 1994 s.2 (UK-11a)", null],
  ])("judges %j", (evidence_ref, problem) => {
    const got = evidenceProblem(gate, { status: "PASSED", evidence_ref });
    if (problem) expect(got).toContain(problem); else expect(got).toBeNull();
  });
  it("lets an untouched gate be empty, and doesn't judge the text of a version that was submitted", () => {
    expect(evidenceProblem(gate, { status: "NOT_STARTED", evidence_ref: "" })).toBeNull();
    const gates = { [gate.key]: { status: "PASSED", evidence_ref: "Legal authority" } };
    expect(gateProblems("NATIVE_RULEPACK_APPROVED", gates)[gate.key]).toHaveLength(1);
    expect(gateProblems("NATIVE_RULEPACK_APPROVED", gates, { checkText: false })[gate.key]).toEqual([]);
  });

  it("gives an example per gate, blocks saving a gate's own name, and fills a reference from the registry", async () => {
    svc.listSourceRevisions.mockImplementation(() => page([{ id: 11, handoff_ref: "UK-11a", title: "VATA 1994 s.2" }]));
    svc.listRulePacks.mockImplementation(() => page([packOf({ status: "ACTIVE" })]));
    svc.draftAvailability.mockResolvedValue(market({ id: 8 }));
    const form = await openForm();
    const refs = within(form).getAllByLabelText("Evidence ref");
    expect(refs[0]).toHaveAttribute("placeholder", "e.g. GB-LEG: VATA 1994 s.2 (UK-11a)");
    expect(refs[3]).toHaveAttribute("placeholder", "e.g. GB-VAT-DOMESTIC-SERVICES v3: 11 fixtures signed");
    refs.forEach((r) => expect(r.placeholder).toMatch(/^e\.g\. /));
    type(refs[0], "Legal authority");
    expect(await within(form).findByText(/This repeats the gate's name/)).toBeInTheDocument();
    expect(refs[0]).toHaveAttribute("aria-invalid", "true");
    click(within(form), "Save draft");
    expect(await within(form).findByText("Correct the evidence ref of gate 01 first.")).toBeInTheDocument();
    expect(svc.draftAvailability).not.toHaveBeenCalled();

    click(within(form), "Pick the evidence of gate 01 from the registry");
    const pick = await within(form).findByLabelText("Registry references for gate 01");
    expect(within(pick).getAllByRole("option").map((o) => o.textContent)).toEqual(expect.arrayContaining([
      "UK-11a: VATA 1994 s.2 (rev 11)", "GB-VAT-DOMESTIC-SERVICES v3 (Active)",
      "GB-VAT-DOMESTIC-SERVICES v3 golden report: 11 passed, 0 failed at abc1234"]));
    type(pick, "UK-11a: VATA 1994 s.2 (rev 11)");
    expect(refs[0]).toHaveValue("UK-11a: VATA 1994 s.2 (rev 11)");
    click(within(form), "Save draft");
    await waitFor(() => expect(svc.draftAvailability).toHaveBeenCalledTimes(1));
  });
});

describe("the inbox reviews first (item 50)", () => {
  const item = (over) => ({ kind: "tax_code_set", id: 2, title: "ZB-TC v2 (1 code)", submitted_by: 9, submitted_at: "2026-12-28T10:30:00Z",
    can_approve: true, reason_if_not: null, reason: "UK pilot codes", summary: "ZB-TC v2 · 1 code: SVC-STD · Removes: DIG-STD / Adds: SVC-STD",
    changes: { removed: ["DIG-STD"], added: ["SVC-STD"], changed: [] }, ...over });
  const MARKET = item({ kind: "market_availability", id: 3, title: "GB VAT B2C_DIGITAL -> NATIVE_RULEPACK_APPROVED", changes: undefined,
    summary: "Market availability #3 · GB VAT · Digital services to consumers" });

  it("says on each row what is inside, and offers no direct approve", async () => {
    svc.listApprovalsInbox.mockImplementation(() => page([item(), MARKET]));
    const { container } = show("inbox", PUBLISHER);
    const rows = await screen.findAllByTestId("inbox-row-title");
    expect(rows.map((r) => r.textContent)).toEqual([item().summary, MARKET.summary]);
    expect(screen.getByTestId("removed-warning")).toHaveTextContent("Removes DIG-STD.");
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows the codes and the comparison, then asks for the reason with the removed warning", async () => {
    svc.listApprovalsInbox.mockImplementation(() => page([item()]));
    svc.listTaxCodeSets.mockImplementation(() => page([LIVE, setOf({ status: "IN_APPROVAL" })]));
    svc.approveInboxItem.mockResolvedValue({ id: 2, status: "APPROVED" });
    show("inbox", PUBLISHER);
    fireEvent.click(await screen.findByRole("button", { name: /^Review and approve/ }));
    const review = await screen.findByRole("dialog", { name: "Review: ZB-TC v2" });
    expect(await within(review).findByRole("cell", { name: "SVC-STD" })).toBeInTheDocument();
    expect(within(review).getByTestId("code-changes")).toHaveTextContent("Compared with the published version (v1)");
    expect(within(review).queryByLabelText(/^Reason/)).not.toBeInTheDocument();
    click(within(review), "Continue to approve");
    let ask = await screen.findByRole("dialog", { name: "Approve: ZB-TC v2" });
    expect(within(ask).getByTestId("removed-warning")).toBeInTheDocument();
    click(within(ask), "Back to the review");
    click(within(await screen.findByRole("dialog", { name: "Review: ZB-TC v2" })), "Continue to approve");
    ask = await screen.findByRole("dialog", { name: "Approve: ZB-TC v2" });
    expect(svc.approveInboxItem).not.toHaveBeenCalled();
    type(within(ask).getByLabelText(/^Reason/), "Codes checked against 741A");
    click(within(ask), "Approve");
    await waitFor(() => expect(svc.approveInboxItem).toHaveBeenCalledWith("tax_code_set", 2, { reason: "Codes checked against 741A" }));
  });

  it("shows the class and the gates of a market, and the facts of a rule pack", async () => {
    svc.listApprovalsInbox.mockImplementation(() => page([MARKET, item({ kind: "rule_pack", id: 5, title: "GB-VAT-DOMESTIC-SERVICES@3", changes: undefined,
      summary: "GB-VAT-DOMESTIC-SERVICES v3 · GB VAT · 11 of 11 fixtures signed" })]));
    svc.listMarketAvailability.mockImplementation(() => page([market({ status: "IN_APPROVAL",
      gates: { [GATES[0].key]: { status: "PASSED", evidence_ref: "GB-LEG: VATA 1994 s.2" } } })]));
    svc.listRulePacks.mockImplementation(() => page([packOf({ status: "IN_APPROVAL" })]));
    show("inbox", PUBLISHER);
    const buttons = await screen.findAllByRole("button", { name: /^Review and approve/ });
    fireEvent.click(buttons[0]);
    const review = await screen.findByRole("dialog", { name: "Review: Market availability #3" });
    expect(await within(review).findByText("Evidence: GB-LEG: VATA 1994 s.2")).toBeInTheDocument();
    expect(within(review).getByText("B2C_DIGITAL")).toBeInTheDocument();
    click(within(review), "Cancel");
    fireEvent.click(buttons[1]);
    const pack = await screen.findByRole("dialog", { name: "Review: GB-VAT-DOMESTIC-SERVICES v3" });
    expect(await within(pack).findByText("11 passed, 0 failed at abc1234")).toBeInTheDocument();
    expect(svc.approveInboxItem).not.toHaveBeenCalled();
  });
});

describe("item 64: panel titles and the wide drawer", () => {
  const wide = (dialog) => expect(dialog.innerHTML + dialog.className).toMatch(/1040px|lg:w-\[/);

  it("market availability: the market in plain words, its number and its status", async () => {
    svc.listMarketAvailability.mockImplementation(() => page([market({ id: 1, transaction_class: "B2B_DIGITAL" })]));
    show("availability");
    fireEvent.click(await screen.findByRole("button", { name: "Open #1" }));
    const dialog = await screen.findByRole("dialog", { name: "GB VAT · Digital services to businesses (#1)" });
    const title = within(dialog).getAllByRole("heading")[0];
    expect(title).toHaveTextContent("GB VAT · Digital services to businesses (#1)Draft");
    expect(title.querySelector("[data-flag='GB']")).toBeTruthy();
    wide(dialog);
  });

  it("a tax-code set: ZB-TC v2, its status and number of codes", async () => {
    svc.listTaxCodeSets.mockImplementation(() => page([setOf({ codes: [code("SVC-STD"), code("DIG-STD")] })]));
    show("tax-codes");
    fireEvent.click(await screen.findByRole("button", { name: "Open ZB-TC v2" }));
    const dialog = await screen.findByRole("dialog", { name: "Tax-code set ZB-TC v2" });
    expect(within(dialog).getAllByRole("heading")[0]).toHaveTextContent("ZB-TC v2Draft2 codes");
    wide(dialog);
  });
});
