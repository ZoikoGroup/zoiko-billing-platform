import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";

import { MemoryRouter } from "react-router-dom";
import { axe } from "../../test/a11y";

// The registry page and its panel together (items 34 to 45, 28 Dec 2026).
vi.setConfig({ testTimeout: 20000 });

const { svc, reg, through } = vi.hoisted(() => {
  const fns = (names) => Object.fromEntries(names.map((k) => [k, vi.fn()]));
  const through = (o) => Object.fromEntries(Object.keys(o).map((k) => [k, (...a) => o[k](...a)]));
  return { through, svc: fns(["getRuleComments", "addRuleComment", "getPackFixtures", "decideFixture", "signAllFixtures", "getRulePackChecklist"]),
           reg: fns(["listRulePacks", "getRulePackCatalogue", "registerRulePack", "rulePackAction", "runRegression", "getRegression", "getRetroPreview",
                     "getEvidenceBundle", "listTaxPeople", "listApprovalsInbox", "amendRulePack"]) };
});
vi.mock("./rulePackReviewService", () => through(svc));
vi.mock("./taxRegistryService", async (importOriginal) => ({ ...(await importOriginal()), ...through(reg) }));

import RulePacksScreen from "./RulePacksScreen";
import { newCasesText } from "./RegressionPanel";
import { CountryCell, TaxTable, resetPeopleCache } from "./shared";

const HASH = `26f2276a${"0".repeat(56)}`;
const CODE = "GB-VAT-DOMESTIC-SERVICES";
const GB = [{ jurisdiction_code: "GB", tax_type: "VAT" }];
const CHEN = "Chen Publisher (chen@zoiko.example)";
const pack = (over = {}) => ({ id: 2, code: CODE, version: "3", status: "IN_APPROVAL", code_hash: HASH, running_code_hash: HASH, integrity: "MATCH",
  markets: GB, rounding_rule: "PER_LINE", rounding_mode: "HALF_UP", required_facts: [], valid_from: null, valid_to: null, maker_user_id: 9,
  created_by_user_id: 9, golden_test_report: { suite: "uk", commit: "a4e70654", passed: 47, failed: 0 }, created_at: "2026-12-28T09:00:00Z",
  runs: { class_name: "UkVatDomesticServicesV3", code_version: "3", running_code_hash: HASH }, newer_code_versions: [], source_dependencies: [],
  live_sources: [], versions_in_use: [], people: { 7: CHEN, 9: "Rae Reviewer (rae@zoiko.example)" }, ...over });
const ACTIVE = { status: "ACTIVE", published_at: "2026-12-28T10:48:00Z", approved_at: "2026-12-28T10:40:00Z", publisher_user_id: 7, checker_user_id: 7, versions_in_use: ["3"] };
const DRAFT_V1 = { id: 3, version: "1", status: "PENDING_REVIEW", versions_in_use: ["3"], golden_test_report: null,
  runs: { class_name: "UkVatDomesticServices", code_version: "1", running_code_hash: HASH } };
const value = { tax: "20.00", lines: [{ outcome: "STANDARD", rate: "20", tax: "20.00" }] };
const fixture = (id) => ({ fixture_id: id, title: `Case ${id}`, code_version: "3", expected: value, actual: value, matches: true });
const signed = (id) => ({ fixture_id: id, decision: "signed", actor_id: 7, actor_label: CHEN, at: "2026-12-28T10:00:00Z" });
const IDS = ["DRAFT-UK-001", "DRAFT-UK-003", "DRAFT-UK-009"];
const PUBLISHER = { id: 7, platform_role: "tax_publisher" };
const REVIEWER = { id: 9, platform_role: "tax_reviewer" };
const versions = [
  { version: "1", class_name: "UkVatDomesticServices", code_hash: HASH, catalogue_default: true, registered: true, retained: true, source_refs: ["S11"] },
  { version: "2", class_name: "UkVatDomesticServicesV2", code_hash: HASH, catalogue_default: false, registered: false, source_refs: ["S11"] }];
const coded = (code, markets, over = {}) => ({ code, version: "1", markets, rounding_rule: "PER_LINE", rounding_mode: "HALF_UP", versions,
  source_dependencies: [{ handoff_ref: `SRC-${markets[0].jurisdiction_code}`, title: null, approved: true, reason: null }], ...over });

let rows;
const setSigned = (ids) => {
  svc.getPackFixtures.mockResolvedValue({ fixtures: IDS.map(fixture), decisions: ids.map(signed) });
  svc.getRulePackChecklist.mockResolvedValue({ code_version: "3", regression_current: true, regression_problem: null, items: [],
    fixtures: { total: 3, signed: ids.length, rejected: 0, pending: 3 - ids.length } });
};
beforeEach(() => {
  [...Object.values(svc), ...Object.values(reg)].forEach((f) => f.mockReset());
  rows = [pack()];
  reg.listRulePacks.mockImplementation(() => Promise.resolve({ items: rows, next_cursor: null }));
  reg.getRulePackCatalogue.mockResolvedValue({ items: [coded(CODE, GB), coded("AU-GST-DOMESTIC-SERVICES", [{ jurisdiction_code: "AU", tax_type: "GST" }])] });
  reg.getRegression.mockResolvedValue({ report: null, current_problem: null });
  reg.getRetroPreview.mockResolvedValue({ retroactive: false, preview: null });
  reg.listTaxPeople.mockResolvedValue({ items: [], next_cursor: null });
  reg.listApprovalsInbox.mockResolvedValue({ items: [{ kind: "rule_pack", id: 2, can_approve: true, reason_if_not: null }], next_cursor: null });
  svc.getRuleComments.mockResolvedValue({ rules: [{ id: "UK-R01", topic: "standard rate", statement: "s", cited_value: "20%" }], commentable: true,
    items: [{ id: 1, rule_id: "UK-R01", text: "Which source?", actor_id: 9, actor_label: "Rae Reviewer (rae@zoiko.example)", actor_role: "tax_reviewer", at: "2026-12-27T10:00:00Z", parent_id: null }] });
  setSigned(IDS);
  resetPeopleCache();
});
afterEach(() => { cleanup(); localStorage.clear(); vi.unstubAllGlobals(); });

const table = () => screen.findByRole("table", { name: "Rule-pack registry versions" });
const openPack = async (user, id = 2) => {
  const view = render(<RulePacksScreen user={user} />, { wrapper: MemoryRouter });
  fireEvent.click(await screen.findByRole("button", { name: `Open #${id}` }));
  const dialog = await screen.findByRole("dialog", { name: new RegExp(`\\(rule pack #${id}\\)$`) });
  await within(dialog).findByRole("list", { name: "Fixtures" });
  return { ...view, dialog };
};
const giveReason = (button) => {
  fireEvent.change(screen.getByLabelText(/^Reason/), { target: { value: "Signed and checked" } });
  fireEvent.click(screen.getAllByRole("button", { name: button }).at(-1));
};
const narrow = () => vi.stubGlobal("matchMedia", (q) => ({ matches: q === "(max-width: 1023.98px)", media: q, addEventListener() {}, removeEventListener() {},
  addListener() {}, removeListener() {} }));

describe("Approve and Publish wait for signatures (item 36)", () => {
  it("disables Approve with the reason and counts, then frees it as soon as the last one is signed", async () => {
    setSigned(IDS.slice(0, 2));
    const { dialog } = await openPack(PUBLISHER);
    const approve = within(dialog).getByRole("button", { name: "Approve" });
    await within(dialog).findByText("Approve needs all fixtures signed · 2 signed · 1 pending");
    expect(approve).toBeDisabled();
    expect(within(dialog).getByTestId("fixture-counts")).toHaveTextContent("2 signed · 0 rejected · 1 pending");
    expect(within(dialog).getByRole("button", { name: /^Fixtures/ })).toHaveTextContent("2 signed · 0 rejected · 1 pending");
    svc.decideFixture.mockResolvedValue(signed(IDS[2]));
    setSigned(IDS);
    fireEvent.click(within(dialog).getByRole("button", { name: `Sign ${IDS[2]}` }));
    await waitFor(() => expect(approve).toBeEnabled());
    expect(within(dialog).queryByText(/Approve needs all fixtures/)).toBeNull();
  });

  it("blocks Publish the same way", async () => {
    rows = [pack({ status: "APPROVED" })];
    setSigned(IDS.slice(0, 1));
    const { dialog } = await openPack(PUBLISHER);
    expect(await within(dialog).findByText("Publish needs all fixtures signed · 1 signed · 2 pending")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Publish" })).toBeDisabled();
  });
});

describe("a toast, and everything on screen follows (item 39)", () => {
  it("after Approve", async () => {
    const { dialog } = await openPack(PUBLISHER);
    const approve = within(dialog).getByRole("button", { name: "Approve" });
    await waitFor(() => expect(approve).toBeEnabled());
    reg.rulePackAction.mockImplementation(async () => { rows = [pack({ status: "APPROVED" })]; return rows[0]; });
    fireEvent.click(approve);
    giveReason("Approve");
    await waitFor(() => expect(within(dialog).getByTestId("success-toast")).toHaveTextContent(`${CODE} v3 approved. Next: Publish.`));
    expect(within(dialog).getByRole("button", { name: "Publish" })).toBeEnabled();
    expect(within(dialog).queryByRole("button", { name: /^(Sign|Reject)\b/ })).toBeNull();                     // item 34
    await waitFor(() => expect(screen.getByRole("table", { hidden: true })).toHaveTextContent("Approved"));
  });

  it("after Publish", async () => {
    rows = [pack({ status: "APPROVED" })];
    const { dialog } = await openPack(PUBLISHER);
    reg.rulePackAction.mockImplementation(async () => { rows = [pack(ACTIVE)]; return rows[0]; });
    fireEvent.click(within(dialog).getByRole("button", { name: "Publish" }));
    await screen.findByRole("dialog", { name: "Publish this rule pack" });
    giveReason("Publish now");
    await waitFor(() => expect(within(dialog).getByTestId("success-toast")).toHaveTextContent(`${CODE} v3 published · now Active`));
    expect(within(dialog).getByTestId("closed-banner")).toHaveTextContent("Active since 28 Dec 2026");
    await waitFor(() => expect(screen.getByRole("table", { hidden: true })).toHaveTextContent("Active"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Dismiss message" }));
    expect(within(dialog).getByTestId("success-toast")).toHaveTextContent("");
  });

  it("says nothing when the server refuses", async () => {
    rows = [pack({ status: "APPROVED" })];
    const { dialog } = await openPack(PUBLISHER);
    reg.rulePackAction.mockRejectedValue(new Error("Publish needs all fixtures signed · 2 signed · 1 pending"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Publish" }));
    await screen.findByRole("dialog", { name: "Publish this rule pack" });
    giveReason("Publish now");
    const again = await screen.findByRole("dialog", { name: "Publish this rule pack" });         // open again, nothing typed is lost
    expect(await within(again).findByText("Publish needs all fixtures signed · 2 signed · 1 pending")).toBeInTheDocument();
    expect(within(dialog).getByTestId("success-toast")).toHaveTextContent("");
  });
});

describe("the flag (item 40)", () => {
  it("is 20 by 15, cannot shrink, and its column has a minimum width", () => {
    render(<TaxTable caption="Rows" columns={[{ key: "country", label: "Country", render: () => <CountryCell code="GB" /> }]} rows={[{ id: 1 }]} />);
    const flag = document.querySelector("img[data-flag]");
    expect([flag.getAttribute("width"), flag.getAttribute("height")]).toEqual(["20", "15"]);
    // max-w-none is the fix: Tailwind's `img { max-width: 100% }` let a table count the flag as 0px wide.
    expect(flag).toHaveClass("max-w-none", "shrink-0", "min-w-5");
    expect(flag.parentElement).toHaveClass("shrink-0");
    expect(screen.getByRole("columnheader", { name: "Country" }).className).toMatch(/min-w-\[/);
    expect(screen.getByRole("cell").className).toMatch(/min-w-\[/);
  });
});

describe("the registry table (item 41)", () => {
  it("keeps Pack, Status, In force and Code hash on one line, with a short hash and no hash in Runs code", async () => {
    rows = [pack(ACTIVE), pack({ ...DRAFT_V1, valid_from: "2011-01-04" })];
    render(<RulePacksScreen user={PUBLISHER} />, { wrapper: MemoryRouter });
    const t = await table();
    const heads = within(t).getAllByRole("columnheader");
    expect(heads.map((h) => h.textContent)).toEqual(["Pack", "Country", "Status", "In force", "Code hash", "Runs code", "Last change", "Open"]);
    for (const row of within(t).getAllByRole("row").slice(1)) {
      const cells = within(row).getAllByRole("cell");
      [0, 2, 3, 4, 5].forEach((i) => expect(cells[i]).toHaveClass("whitespace-nowrap"));
      expect(within(cells[4]).getByText("26f2276a…")).toHaveAttribute("title", HASH);
      expect(within(cells[4]).getByRole("button", { name: /^Copy the code hash/ })).toBeInTheDocument();
      expect(cells[5]).not.toHaveTextContent("26f2276a");
      // !sticky: index.css gives every td `position: relative`, which would win over a plain `sticky`.
      expect(cells.at(-1)).toHaveClass("!sticky", "right-0", "text-right");
      expect(within(cells.at(-1)).getByRole("button", { name: /^Open/ })).toBeInTheDocument();
    }
    expect(t).toHaveTextContent("Always · open-ended");
    expect(t).toHaveTextContent("From 4 Jan 2011 · open-ended");
    expect(t).toHaveTextContent("UkVatDomesticServicesV3 · v3");
  });

  it("copies the whole hash", async () => {
    const writeText = vi.fn().mockResolvedValue();
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { clipboard: { writeText } }));
    render(<RulePacksScreen user={PUBLISHER} />, { wrapper: MemoryRouter });
    fireEvent.click(within(await table()).getByRole("button", { name: /^Copy the code hash/ }));
    expect(writeText).toHaveBeenCalledWith(HASH);
    expect(await screen.findByText("Copied")).toBeInTheDocument();
  });

  it("turns into cards below 1024px, each with its Open button", async () => {
    narrow();
    rows = [pack(ACTIVE), pack(DRAFT_V1)];
    const { container } = render(<RulePacksScreen user={PUBLISHER} />, { wrapper: MemoryRouter });
    const cards = await screen.findByRole("list", { name: "Rule-pack registry versions" });
    expect(screen.queryByRole("table")).toBeNull();
    expect(within(cards).getAllByRole("button", { name: /^Open/ })).toHaveLength(2);
    expect(cards).toHaveTextContent("Always · open-ended");
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("the packs in code (item 42)", () => {
  it("are grouped by country, closed for all countries and open for the one chosen", async () => {
    render(<RulePacksScreen user={REVIEWER} />, { wrapper: MemoryRouter });
    const uk = await screen.findByRole("button", { name: /^United Kingdom.*1 pack · 1 version not registered/ });
    const au = screen.getByRole("button", { name: /^Australia/ });
    expect([uk, au].map((b) => b.getAttribute("aria-expanded"))).toEqual(["false", "false"]);
    expect(screen.queryByRole("listitem", { name: CODE })).toBeNull();
    fireEvent.click(uk);
    fireEvent.click(au);
    // Each card holds its own sources, and nobody else's.
    const card = screen.getByRole("listitem", { name: CODE });
    expect(card).toHaveClass("border");
    expect(card).toHaveTextContent("SRC-GB");
    expect(card).not.toHaveTextContent("SRC-AU");
    expect(card.querySelector("img[data-flag]")).toBeInTheDocument();
    expect(within(card).getByText("Not registered")).toHaveClass("rounded-full");
    expect(within(card).getByText("In retention.json")).toHaveClass("rounded-full");
    expect(card).toHaveTextContent("code exists, no registry version yet");
    fireEvent.change(screen.getByLabelText("Filter by country"), { target: { value: "GB" } });
    expect(screen.getByRole("button", { name: /^United Kingdom/ })).toHaveAttribute("aria-expanded", "true");
    expect(screen.queryByRole("button", { name: /^Australia/ })).toBeNull();
  });

  it("registers a version only when asked to", async () => {
    reg.registerRulePack.mockResolvedValue(pack({ id: 4, version: "2", status: "PENDING_REVIEW" }));
    render(<RulePacksScreen user={REVIEWER} />, { wrapper: MemoryRouter });
    fireEvent.click(await screen.findByRole("button", { name: /^United Kingdom/ }));
    expect(screen.queryByRole("button", { name: "Register draft" })).toBeNull();      // the suggested version is registered already
    expect(reg.registerRulePack).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Register v2 as a draft" }));
    await waitFor(() => expect(reg.registerRulePack).toHaveBeenCalledWith({ code: CODE, version: "2" }));
  });
});

describe("the panel (items 43 and 44)", () => {
  it("is a wide drawer; flag, name, status and a small number stay above the part that scrolls", async () => {
    const { dialog } = await openPack(PUBLISHER);
    const heading = within(dialog).getByRole("heading", { level: 2 });
    expect(heading).toHaveTextContent(new RegExp(`^${CODE} v3In approval#2$`));
    expect(heading.querySelector("img[data-flag]")).toBeInTheDocument();
    expect(within(heading).getByText("#2")).toHaveClass("text-xs");
    const drawer = dialog.querySelector(".h-dvh") || dialog;
    expect(drawer.className).toMatch(/lg:max-w-\[1040px\]/);
    const scroller = drawer.querySelector(".overflow-y-auto");
    expect(scroller).not.toContainElement(heading);
    expect(scroller).not.toContainElement(within(dialog).getByRole("button", { name: /close/i }));
    expect(scroller).toContainElement(within(dialog).getByRole("button", { name: /^Overview/ }));
  });

  it("shows Overview in two columns, code on the left and status on the right", async () => {
    const { dialog } = await openPack(PUBLISHER);
    const lists = within(dialog).getByRole("region", { name: "Overview" }).querySelectorAll("dl");
    const labels = [...lists].map((l) => [...l.querySelectorAll("dt")].map((d) => d.textContent));
    expect(labels).toEqual([["Pack", "Country", "Code hash (approved)", "Code hash (running)", "Integrity", "Markets", "In force for tax dates"],
                            ["Status", "Runs code", "Rounding", "Required facts", "Notes"]]);
    expect(lists[0].parentElement.className).toMatch(/lg:grid-cols-/);
  });
});

describe("a published version is read-only (item 45)", () => {
  it.each([["publisher", PUBLISHER], ["reviewer", REVIEWER]])("shows a %s the banner, the evidence and old comments, and no workflow action", async (_n, user) => {
    rows = [pack(ACTIVE)];
    const { dialog, container } = await openPack(user);
    expect(within(dialog).getByTestId("closed-banner")).toHaveTextContent(new RegExp(`^Active since 28 Dec 2026, \\d\\d:\\d\\d · published by ${CHEN.replace(/[()]/g, "\\$&")}`));
    ["Sources", "Checklist", "Rules", "History", "Evidence"].forEach((n) => fireEvent.click(within(dialog).getByRole("button", { name: new RegExp(`^${n}`) })));
    expect(within(dialog).queryByRole("button", { name: /^(Validate|Run regression|Submit|Sign|Reject|Approve|Publish|Add comment|Reply|Set start date|Replace|Attach)\b/ })).toBeNull();
    expect(within(dialog).queryByRole("textbox")).toBeNull();
    expect(within(dialog).queryByRole("region", { name: "Actions" })).toBeNull();
    expect(within(dialog).queryByTestId("pack-progress")).toBeNull();
    expect(within(dialog).getByText("Which source?")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: /Export evidence \(JSON\)/ })).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Printable summary" })).toBeVisible();
    // Item 35: names in the timeline too, never "user #7" or "#9".
    expect(within(dialog).getByRole("region", { name: "History" })).toHaveTextContent(CHEN);
    expect(within(dialog).getByRole("region", { name: "History" }).textContent).not.toMatch(/#\d/);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("marks a draft beside it as not in use, on the registry page", async () => {
    rows = [pack(ACTIVE), pack(DRAFT_V1)];
    render(<RulePacksScreen user={PUBLISHER} />, { wrapper: MemoryRouter });
    const t = await table();
    expect(within(t).getByText("Draft · not in use")).toBeInTheDocument();
    expect(within(t).getByText("Active")).toBeInTheDocument();
    cleanup();
    rows = [pack({ ...DRAFT_V1, versions_in_use: [] })];
    render(<RulePacksScreen user={PUBLISHER} />, { wrapper: MemoryRouter });
    expect(within(await table()).queryByText(/not in use/)).toBeNull();
  });
});

describe("the regression in plain words (item 38)", () => {
  it("says why every case is new, on a line under its chip", async () => {
    reg.getRegression.mockResolvedValue({ current_problem: null, report: { cases: 6, fixture_sets: ["uk_au_v1"], changed: [], unchanged: 0,
      new_cases: ["a", "b", "c", "d", "e", "f"], generated_at: "2026-12-28T10:00:00Z" } });
    const { dialog } = await openPack(PUBLISHER);
    fireEvent.click(within(dialog).getByRole("button", { name: /^Checklist/ }));
    expect(await within(dialog).findByText("No earlier published pack for this country to compare with, so all 6 cases are new.")).toBeVisible();
    const chip = within(dialog).getByText("Regression report current").closest("p");
    expect(chip).not.toHaveTextContent(/6 cases/);
    expect(newCasesText({ cases: 6, new_cases: ["a"] }, "rule_pack")).toBe("1 case had no earlier result to compare with, so it is new.");
    expect(newCasesText({ cases: 6, new_cases: [] }, "rule_pack")).toBeNull();
  });
});
