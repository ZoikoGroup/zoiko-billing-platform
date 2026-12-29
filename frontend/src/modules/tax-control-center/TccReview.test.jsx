import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { axe } from "../../test/a11y";

// Items 178 to 185 (29 Dec 2026). The backend decides about gate texts and sources: tests/privacy/test_tcc_review_178_184.py.
vi.setConfig({ testTimeout: 20000 });

const { svc, review, current } = vi.hoisted(() => {
  const empty = () => Promise.resolve({ items: [], next_cursor: null });
  const lazy = (make) => new Proxy({}, { get: (o, k) => (o[k] ||= vi.fn(make)) });
  return { current: { user: null }, svc: lazy(empty), review: lazy(() => Promise.resolve({})) };
});
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("../../service/mfaSettings", () => ({ useMfaSettings: () => ({ tenantEnabled: true, staffRequired: false, loaded: true }), loadMfaSettings: vi.fn(), resetMfaSettings: vi.fn() }));
vi.mock("./taxRegistryService", async (importOriginal) => {
  const real = await importOriginal();
  return { ...Object.fromEntries(Object.keys(real).map((k) => [k, (...a) => svc[k](...a)])), fetchAllPages: real.fetchAllPages };
});
vi.mock("./rulePackReviewService", async (importOriginal) =>
  Object.fromEntries(Object.keys(await importOriginal()).map((k) => [k, (...a) => review[k](...a)])));

import TaxControlCenterPage from "./TaxControlCenterPage";
import { GATES, gateTextProblem, templateText } from "./gates";
import { inboxItem, packItem, rateItem } from "./itemLabels";
import { plainProblem } from "./plainText";
import { resetPeopleCache } from "./shared";

const page = (items) => Promise.resolve({ items, next_cursor: null });
const show = (path) => render(
  <MemoryRouter initialEntries={[`/super-admin/tax/${path}`]}>
    <Routes><Route path="/super-admin/tax/:section" element={<TaxControlCenterPage />} /></Routes>
  </MemoryRouter>,
);
const type = (el, value) => fireEvent.change(el, { target: { value } });
const click = (root, name) => fireEvent.click(root.getByRole("button", { name }));
const PEOPLE = [
  { id: 9, name: "Mara Maker", email: "mara@example.com", platform_roles: ["TAX_REVIEWER"], active: true },
  { id: 7, name: "Chen Checker", email: "chen@example.com", platform_roles: ["TAX_PUBLISHER"], active: true },
];
const REVIEWER = { id: 9, role: "super_admin", platform_role: "tax_reviewer" };
const PUBLISHER = { id: 7, role: "super_admin", platform_role: "tax_publisher" };
const SHA = "47b1d009".padEnd(40, "a1");
const AU = "AU-GST-DOMESTIC-SERVICES";
const pack = (over = {}) => ({ id: 12, code: AU, version: "3", status: "PENDING_REVIEW", markets: [{ jurisdiction_code: "AU", tax_type: "GST" }], default_timezone: null,
  valid_from: null, rounding_rule: "PER_DOCUMENT", rounding_mode: "HALF_UP", required_facts: [], source_dependencies: [], golden_test_report: null,
  created_by_user_id: 9, created_at: "2026-12-20T09:00:00Z", people: { 9: "Mara Maker (mara@example.com)" }, ...over });
const market = (over = {}) => ({ id: 5, jurisdiction_id: 1, tax_type_id: 2, jurisdiction_code: "GB", tax_type: "VAT", transaction_class: "B2C_DIGITAL", mode: "NATIVE_RULEPACK_APPROVED",
  status: "IN_APPROVAL", gates: {}, valid_from: "2026-01-01", created_by_user_id: 9, maker_user_id: 9, created_at: "2026-12-20T09:00:00Z",
  people: { 9: "Mara Maker (mara@example.com)" }, ...over });
const DECIDERS = { people: ["Tess Approver (tess@example.com)", "Chen Checker (chen@example.com)"], you_can: true, not_you: null, without_you: ["Tess Approver (tess@example.com)"] };
const FIXTURE = { fixture_id: "DRAFT-AU-001", title: "One line", matches: true, inputs: {}, expected: {}, actual: {} };

beforeEach(() => {
  current.user = REVIEWER;
  vi.clearAllMocks();
  svc.listTaxPeople.mockImplementation(() => page(PEOPLE));
  svc.getTenantDeciders.mockResolvedValue(DECIDERS);
  svc.getGateReferences.mockResolvedValue({ groups: [] });
  svc.getRulePackCatalogue.mockResolvedValue({ items: [] });
  review.getRuleComments.mockResolvedValue({ items: [], rules: [], commentable: false });
  review.getPackFixtures.mockResolvedValue({ fixtures: [FIXTURE], decisions: [] });
  review.getRulePackChecklist.mockResolvedValue({ code_version: "3", running_commit: SHA, fixtures: { total: 1, signed: 0, rejected: 0, pending: 1 },
    regression_current: false, regression_problem: "not run yet", items: [] });
});
afterEach(() => { cleanup(); resetPeopleCache(); localStorage.clear(); vi.unstubAllGlobals(); });

const WHY = "Gate 07 names no market";
const KEYS = GATES.map((g) => g.key);
const seven = GATES.find((g) => g.no === "07");
const TEMPLATE = "Market availability #<number>, AU GST, <class>";
const auMarket = (over = {}) => market({ id: 7, jurisdiction_id: 3, tax_type_id: 4, jurisdiction_code: "AU", tax_type: "GST", transaction_class: "B2B_SERVICES", ...over });
const NAME = "#7 · AU GST · Services to businesses";
const inboxRow = (over = {}) => ({ kind: "market_availability", id: 7, title: "AU GST B2B_SERVICES -> NATIVE_RULEPACK_APPROVED", country_code: "AU",
  summary: "Market availability #7 · AU GST · Services to businesses", sentence: 'Australia GST, services to businesses: set to "Native rule pack approved"',
  submitted_by: 9, submitted_at: "2026-12-28T09:00:00Z", can_approve: true, reason_if_not: null, reason: "All gates pass",
  gate_warnings: [{ gate: seven.key, message: 'still contains template text: "#<number>"', refused: true }], gate_07: { status: "PASSED", evidence_ref: TEMPLATE }, ...over });
const openInbox = async (over) => {
  current.user = PUBLISHER;
  svc.listApprovalsInbox.mockImplementation(() => page([inboxRow(over)]));
  svc.listMarketAvailability.mockImplementation(() => page([auMarket()]));
  show("inbox");
  return screen.findByRole("button", { name: /^Review and approve/ });
};
const openMarket = async (over, user) => {
  current.user = user;
  svc.listMarketAvailability.mockImplementation(() => page([auMarket(over)]));
  if (over.status === "IN_APPROVAL") svc.listApprovalsInbox.mockImplementation(() => page([inboxRow()]));
  show("availability?open=7");
  return within(await screen.findByRole("dialog"));
};
const at = (width) => vi.stubGlobal("matchMedia", (q) => {
  const max = /max-width:\s*([\d.]+)px/.exec(q);
  return { matches: Boolean(max) && width <= Number(max[1]), media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} };
});

describe("178: template text and the market's own number", () => {
  it.each(["#<number>", "#<…>", "<class>", "<...>", "see <CLASS NAME>"])("finds %s", (t) => expect(templateText(t)).toBeTruthy());
  it.each(["", null, "5 < 7 and 9 > 8", "rates <10% or >20%", "<https://www.legislation.gov.au/x>", "Rule pack #3"])("leaves %s alone", (t) => expect(templateText(t)).toBeNull());

  it("checks notes too, and gate 07 against the draft's number once it has one", () => {
    const g1 = GATES[0];
    expect(gateTextProblem(g1, { evidence_ref: "AU-10 (rev 16)", notes: "for <class>" })).toMatchObject({ field: "notes" });
    expect(gateTextProblem(seven, { status: "PASSED", evidence_ref: "Market availability #6" }, 7).text).toBe("This names market availability #6, but this market is #7.");
    expect(gateTextProblem(seven, { status: "PASSED", evidence_ref: "Done in December" }, 7).text).toMatch(/own number: Market availability #7/);
    expect(gateTextProblem(seven, { status: "PASSED", evidence_ref: "Market availability #70" }, 7)).not.toBeNull();
    for (const [text, id] of [["Market availability #7, AU GST", 7], ["Registry entry #7", 7], ["Market availability #1", undefined], ["", 7]]) expect(gateTextProblem(seven, { status: "PASSED", evidence_ref: text }, id)).toBeNull();
    expect(gateTextProblem(g1, { status: "PASSED", evidence_ref: "Market availability #1" }, 7)).toBeNull();
  });

  it("stops the form before saving, and says what to do about the server's messages", async () => {
    const dialog = await openMarket({ status: "PENDING_REVIEW", maker_user_id: null }, REVIEWER);
    click(dialog, "Amend");
    const form = await screen.findByRole("dialog", { name: "Amend availability #7" });
    const ref = document.getElementById(`gate-${seven.key}-ev`);
    type(ref, "Market availability #6, AU GST");
    expect(ref).toHaveAttribute("aria-invalid", "true");
    expect(form).toHaveTextContent("This names market availability #6, but this market is #7.");
    type(ref, TEMPLATE);
    click(within(form), "Save changes");
    expect(within(form).getByText(/^Correct gate 07 first: Replace the template text #<number>/)).toBeInTheDocument();
    expect(svc.amendAvailability).not.toHaveBeenCalled();
    expect(plainProblem(`Gate ${seven.key} still contains template text: "#<number>".`)).toMatch(/^Gate 07 .*replace that text with the real value\.$/);
    expect(plainProblem(`Gate ${seven.key} names market availability #6, but this market is #7.`)).toMatch(/Insert reference offers this draft's own number\.$/);
  });
});

describe("179: Reject in the review step", () => {
  it("rejects from the review with the same reason rules, and can go back", async () => {
    svc.rejectInboxItem.mockResolvedValue({ id: 7, status: "REJECTED" });
    fireEvent.click(await openInbox());
    const review = await screen.findByRole("dialog", { name: "Review: Market availability #7" });
    expect(within(review).getAllByRole("button").map((b) => b.textContent)).toEqual(expect.arrayContaining(["Cancel", "Reject", "Continue to approve"]));
    await within(review).findByTestId("gate-count");
    expect(await axe(review)).toHaveNoViolations();
    click(within(review), "Reject");
    const reject = await screen.findByRole("dialog", { name: "Reject: Market availability #7" });
    click(within(reject), "Back to the review");
    click(within(await screen.findByRole("dialog", { name: /^Review: / })), "Reject");
    const again = within(await screen.findByRole("dialog", { name: /^Reject: / }));
    click(again, "Reject");                                       // the suggested start alone is not a reason
    expect(again.getByText(/^Say what is wrong/)).toBeInTheDocument();
    type(again.getByLabelText(/^Reason/), "Too short".slice(0, 5));
    click(again, "Reject");
    expect(again.getByText(/at least 10 characters\.$/)).toBeInTheDocument();
    expect(svc.rejectInboxItem).not.toHaveBeenCalled();
    type(again.getByLabelText(/^Reason/), WHY);
    click(again, "Reject");
    await waitFor(() => expect(svc.rejectInboxItem).toHaveBeenCalledWith("market_availability", 7, WHY));
    expect(svc.approveInboxItem).not.toHaveBeenCalled();
  });

  it("isn't offered to somebody who can't decide the item", async () => {
    current.user = REVIEWER;
    svc.listApprovalsInbox.mockImplementation(() => page([inboxRow({ can_approve: false, reason_if_not: "You prepared it." })]));
    show("inbox");
    await screen.findByTestId("inbox-row-title");
    expect(screen.queryByRole("button", { name: /^Re(ject|view)/ })).toBeNull();
  });
});

describe("180: every dialog says which item it is for", () => {
  const says = async (text) => expect(await screen.findByTestId("dialog-item")).toHaveTextContent(text);
  it.each([["VALIDATED", "Submit for approval", REVIEWER], ["IN_APPROVAL", "Approve", PUBLISHER], ["IN_APPROVAL", "Reject", PUBLISHER], ["APPROVED", "Publish", PUBLISHER],
    ["PENDING_REVIEW", "Withdraw draft", REVIEWER]])("market %s: %s", async (status, button, user) => {
    const dialog = await openMarket({ status, ...(status === "PENDING_REVIEW" ? { maker_user_id: null } : {}) }, user);
    await waitFor(() => expect(dialog.getByRole("button", { name: button })).toBeEnabled());
    click(dialog, button);
    await says(NAME);
  });

  it.each([["IN_APPROVAL", "Reject"], ["APPROVED", "Publish"]])("rule pack %s: %s", async (status, button) => {
    current.user = PUBLISHER;
    svc.listRulePacks.mockImplementation(() => page([pack({ status, maker_user_id: 9 })]));
    review.getRulePackChecklist.mockResolvedValue({ code_version: "3", running_commit: SHA, fixtures: { total: 1, signed: 1, rejected: 0, pending: 0 },
      regression_current: true, regression_problem: null, items: [] });
    review.getPackFixtures.mockResolvedValue({ fixtures: [], decisions: [] });
    show("rule-packs?open=12");
    const dialog = within(await screen.findByRole("dialog"));
    await waitFor(() => expect(dialog.getAllByRole("button", { name: button })[0]).toBeEnabled());
    fireEvent.click(dialog.getAllByRole("button", { name: button })[0]);
    await says("#12 · AU-GST-DOMESTIC-SERVICES v3");
  });

  it("tax-code set", async () => {
    current.user = PUBLISHER;
    svc.listTaxCodeSets.mockImplementation(() => page([{ id: 2, code: "ZB-TC", version: 2, status: "IN_APPROVAL", codes: [], created_by_user_id: 9, maker_user_id: 9, created_at: "2026-12-20T09:00:00Z" }]));
    show("tax-codes?open=2");
    const dialog = within(await screen.findByRole("dialog"));
    await waitFor(() => expect(dialog.getByRole("button", { name: "Reject" })).toBeEnabled());
    click(dialog, "Reject");
    await says("#2 · ZB-TC v2");
  });

  it("both steps of the inbox", async () => {
    fireEvent.click(await openInbox());
    await says(NAME);
    click(screen, "Continue to approve");
    await screen.findByRole("dialog", { name: /^Approve: / });
    await says(NAME);
  });

  it("the words for the other kinds", () => {
    expect(rateItem({ id: 36, component_code: "AU-GST", tax_code: "STANDARD", rate_percent: "10.0000" })).toBe("#36 · AU-GST · STANDARD · 10%");
    expect(packItem({ id: 3, code: "GB-VAT", version: "3" })).toBe("#3 · GB-VAT v3");
    expect(inboxItem({ kind: "rule_pack", id: 3, summary: "GB-VAT v3 · GB VAT · 9 of 9 fixtures signed", title: "x" })).toBe("#3 · GB-VAT v3 · GB VAT");
    expect(inboxItem({ kind: "staged_rate", id: 36, summary: null, title: "AU-GST STANDARD/GENERAL 10%" })).toBe("#36 · AU-GST STANDARD/GENERAL 10%");
  });
});

describe("181: draft a corrected copy of a rejected market", () => {
  const gates = Object.fromEntries(KEYS.map((k) => [k, { status: "PASSED", evidence_ref: k === seven.key ? TEMPLATE : `AU-10 (rev 16) for ${k.slice(0, 5)}`, notes: "" }]));
  const REJECTED = { status: "REJECTED", gates, notes: "Old note", rejection_reason: WHY, tenant_config_permitted: true };

  it("opens a new draft with everything but gate 07, and leaves the rejected one alone", async () => {
    svc.draftAvailability.mockResolvedValue(auMarket({ id: 8, status: "PENDING_REVIEW", maker_user_id: null }));
    const dialog = await openMarket(REJECTED, REVIEWER);
    click(dialog, "Draft a corrected copy");
    const form = await screen.findByRole("dialog", { name: "Draft a corrected copy of #7" });
    expect(within(form).getByTestId("copy-of")).toHaveTextContent(`Copied from ${NAME}Why it was rejected: ${WHY}`);
    expect(document.getElementById(`gate-${KEYS[0]}-ev`)).toHaveValue(gates[KEYS[0]].evidence_ref);
    expect(document.getElementById(`gate-${seven.key}-ev`)).toHaveValue("");
    for (const label of [/^Jurisdiction/, /^Tax type/]) expect(within(form).getByLabelText(label)).toBeDisabled();
    expect(await axe(form)).toHaveNoViolations();
    click(within(form), "Save draft");
    await waitFor(() => expect(svc.draftAvailability).toHaveBeenCalledTimes(1));
    const sent = svc.draftAvailability.mock.calls[0][0];
    expect(sent).toMatchObject({ jurisdiction_id: 3, tax_type_id: 4, tenant_config_permitted: true });
    expect([sent.transaction_class, sent.mode].map((v) => v.toUpperCase())).toEqual(["B2B_SERVICES", "NATIVE_RULEPACK_APPROVED"]);
    expect(sent.notes).toBeUndefined();
    expect(sent.gates[KEYS[0]]).toEqual({ status: "PASSED", evidence_ref: gates[KEYS[0]].evidence_ref });
    expect(sent.gates[seven.key]).toEqual({ status: "NOT_STARTED" });
    expect(svc.amendAvailability).not.toHaveBeenCalled();
    expect(svc.availabilityAction).not.toHaveBeenCalled();
  });

  it.each([["ACTIVE", REVIEWER], ["REJECTED", PUBLISHER]])("isn't offered on %s to role %#", async (status, user) => {
    const dialog = await openMarket({ status }, user);
    expect(dialog.queryByRole("button", { name: "Draft a corrected copy" })).toBeNull();
  });
});

describe("182: gate problems before approving", () => {
  it("in the row, in the review and in the approval", async () => {
    const button = await openInbox();
    const row = button.closest("tr");
    expect(within(row).getByTestId("market-warning")).toHaveTextContent('Gate 07 still contains template text: "#<number>".');
    expect(within(row).getByTestId("gate-07-line")).toHaveTextContent(`Gate 07: ${TEMPLATE}`);
    expect(within(row).getByTestId("gate-07-line")).toHaveAttribute("title", TEMPLATE);
    fireEvent.click(button);
    const review = within(await screen.findByRole("dialog", { name: /^Review: / }));
    expect(review.getByTestId("market-warning")).toBeInTheDocument();
    expect(review.getByTestId("gate-07-line")).toHaveTextContent(TEMPLATE);
    click(review, "Continue to approve");
    expect(within(await screen.findByRole("dialog", { name: /^Approve: / })).getByTestId("market-warning")).toBeInTheDocument();
  });

  it("says when gate 07 is empty, and shows nothing for other kinds", async () => {
    await openInbox({ gate_warnings: [], gate_07: { status: "NOT_STARTED", evidence_ref: null } });
    expect(screen.getByTestId("gate-07-line")).toHaveTextContent("Gate 07: nothing written (not started)");
    expect(screen.queryByTestId("market-warning")).toBeNull();
    cleanup();
    svc.listApprovalsInbox.mockImplementation(() => page([inboxRow({ kind: "tax_code_set", summary: "ZB-TC v2 · 2 codes", gate_07: undefined, gate_warnings: undefined })]));
    show("inbox");
    await screen.findByRole("button", { name: /^Review and approve/ });
    expect(screen.queryByTestId("market-checks")).toBeNull();
  });
});

describe("183: closed versions", () => {
  const ALL = [auMarket({ id: 1, status: "ACTIVE" }), auMarket({ id: 2, status: "SUPERSEDED" }), auMarket({ id: 3, status: "REJECTED" }), auMarket({ id: 4, status: "WITHDRAWN" }),
    auMarket({ id: 5, status: "PENDING_REVIEW" }), market({ id: 6, status: "REJECTED" }), market({ id: 9, status: "ACTIVE" })];
  const shown = () => screen.getAllByRole("button", { name: /^Open #/ }).map((b) => b.getAttribute("aria-label"));

  it("are hidden until Hide closed is unticked, then muted, and never counted", async () => {
    svc.listMarketAvailability.mockImplementation(({ includeWithdrawn }) => page(ALL.filter((v) => includeWithdrawn || v.status !== "WITHDRAWN")));
    show("availability");
    await screen.findByRole("button", { name: "Open #1" });
    const hide = screen.getByLabelText("Hide closed");
    expect(hide).toBeChecked();
    expect(shown().sort()).toEqual(["Open #1", "Open #5", "Open #9"]);
    const counts = () => [screen.getByTestId("country-summary-AU").textContent, screen.getByTestId("country-summary-GB").textContent];
    const before = counts();
    expect(before[0]).toMatch(/2 current: 1 active, 1 /);
    expect(before[1]).toMatch(/1 current: 1 active$/);
    fireEvent.click(hide);
    await screen.findByRole("button", { name: "Open #4" });
    expect(shown()).toHaveLength(7);
    expect(counts()).toEqual(before);
    for (const v of ALL) {
      const muted = screen.getByRole("button", { name: `Open #${v.id}` }).closest("tr").className.includes("bg-slate-100");
      expect(muted).toBe(!["ACTIVE", "PENDING_REVIEW"].includes(v.status));
    }
  });
});

describe("185: lists from 1280 to 1440px", () => {
  const heads = async () => { const t = await screen.findByRole("table"); return within(t).getAllByRole("columnheader").map((h) => h.textContent); };
  const LISTS = [
    ["availability", () => svc.listMarketAvailability.mockImplementation(() => page([auMarket()])), ["#", "Country", "Class", "Status", "Open"], ["Last change"]],
    ["rule-packs", () => svc.listRulePacks.mockImplementation(() => page([pack()])), ["Pack", "Country", "Status", "Open"], ["Runs code", "Last change"]],
    ["sources", () => svc.listSourceRevisions.mockImplementation(() => page([{ id: 1, title: "Act", handoff_ref: "AU-10", source_tier: "PRIMARY", authority: "ATO", country_code: "AU", evidence_status: "CAPTURED", created_at: "2026-12-20T09:00:00Z" }])),
      ["Title", "Country", "Ref", "Evidence", "Open"], ["Authority", "Tier", "Registered"]],
    ["inbox", () => svc.listApprovalsInbox.mockImplementation(() => page([inboxRow()])), ["What is being approved", "Kind", "Decision"], ["Asked"]],
  ];
  it.each(LISTS)("%s leaves out its low-value columns at 1280 and shows them at 1440", async (section, load, keep, low) => {
    current.user = PUBLISHER;
    load();
    for (const [width, there] of [[1280, false], [1439, false], [1440, true]]) {
      at(width);
      show(section);
      const got = await heads();
      expect(got).toEqual(expect.arrayContaining(keep));
      for (const c of low) expect(got.includes(c)).toBe(there);
      cleanup();
    }
  });

  it("keeps every column on the cards below 1280", async () => {
    at(1279);
    LISTS[0][1]();
    show("availability");
    expect(await screen.findByText("Last change", { selector: "dt" })).toBeInTheDocument();
  });
});
