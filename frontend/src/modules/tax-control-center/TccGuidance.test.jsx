import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { axe } from "../../test/a11y";

// Items 162 to 177 (29 Dec 2026). Display only: the backend keeps every rule, and tests/privacy/test_tcc_guidance.py checks what it says.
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
import { commitWarning, isPlaceholder, noStartDate, runUrlWarning } from "./RulePackDetail";
import { suggestedVersion } from "./RulePackCatalogue";
import { groupsFor, joinReferences } from "./gateReferences";
import { GATES, copiedGates, gateCount, gateExample } from "./gates";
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
const RUN = "https://github.com/ZoikoGroup/zoiko-billing-platform/actions/runs/123456789";
const AU = "AU-GST-DOMESTIC-SERVICES";
const pack = (over = {}) => ({ id: 12, code: AU, version: "3", status: "PENDING_REVIEW", markets: [{ jurisdiction_code: "AU", tax_type: "GST" }], default_timezone: null,
  valid_from: null, rounding_rule: "PER_DOCUMENT", rounding_mode: "HALF_UP", required_facts: [], source_dependencies: [], golden_test_report: null,
  created_by_user_id: 9, created_at: "2026-12-20T09:00:00Z", people: { 9: "Mara Maker (mara@example.com)" }, ...over });
const market = (over = {}) => ({ id: 5, jurisdiction_id: 1, jurisdiction_code: "GB", tax_type: "VAT", transaction_class: "B2C_DIGITAL", mode: "NATIVE_RULEPACK_APPROVED",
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
afterEach(() => { cleanup(); resetPeopleCache(); });

const openPack = async (over, user = REVIEWER, query = "?open=12") => {
  current.user = user;
  svc.listRulePacks.mockImplementation(() => page([pack(over)]));
  show(`rule-packs${query}`);
  const dialog = within(await screen.findByRole("dialog"));
  await dialog.findByTestId("pack-duties");
  return dialog;
};

describe("162: Register draft asks which version", () => {
  const v = (version, over) => ({ version, class_name: `AuV${version}`, code_hash: `hash-${version}`, registered: false, retained: false, ...over });
  const VERSIONS = [v("1", { catalogue_default: true }), v("2"), v("3", { retained: true })];

  it("suggests the newest version kept in retention.json", () => {
    expect(suggestedVersion([v("1", { retained: true }), v("2"), v("3", { retained: true }), v("4")]).version).toBe("3");
    expect(suggestedVersion([v("1")])).toBeNull();
  });

  it("pre-selects v3 with its code hash, calls the older ones usually not needed, and registers the chosen one", async () => {
    svc.getRulePackCatalogue.mockResolvedValue({ items: [{ code: AU, version: "1", markets: pack().markets, versions: VERSIONS, source_dependencies: [] }] });
    svc.registerRulePack.mockResolvedValue(pack());
    show("rule-packs");
    fireEvent.click(await screen.findByRole("button", { name: /^Australia/ }));
    for (const n of [1, 2, 3]) expect(screen.getByRole("button", { name: `Register v${n} as a draft` })).toBeInTheDocument();
    click(screen, "Register draft");
    expect(svc.registerRulePack).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    const radios = within(dialog).getAllByRole("radio");
    expect(radios.map((r) => [r.value, r.checked])).toEqual([["3", true], ["2", false], ["1", false]]);
    expect(radios[0].closest("label")).toHaveTextContent("hash-3");
    expect(radios[0].closest("label")).not.toHaveTextContent(/usually not needed/);
    for (const r of radios.slice(1)) expect(r.closest("label")).toHaveTextContent(/usually not needed/);
    expect(await axe(dialog)).toHaveNoViolations();
    click(within(dialog), "Register v3 as a draft");
    await waitFor(() => expect(svc.registerRulePack).toHaveBeenCalledWith({ code: AU, version: "3" }));
  });
});

describe("163: the golden-test report form", () => {
  it.each(["test", "TODO", "n/a", "xxx", "aaaa", "0000000", "abc1234", "1234567", "https://example.com/run/1"])("takes %s for a placeholder", (t) => expect(isPlaceholder(t)).toBe(true));
  it.each(["CI - Test Gate", "tests/golden/test_au_v3.py", SHA, SHA.slice(0, 7), RUN, ""])("takes %s for a real value", (t) => expect(isPlaceholder(t)).toBe(false));
  it("warns on a wrong commit or address", () => {
    expect(commitWarning("not-a-sha", SHA)).toMatch(/doesn't look like a commit/);
    expect(commitWarning("deadbee", SHA)).toMatch(/runs another commit \(47b1d009/);
    expect(commitWarning(SHA.slice(0, 8), SHA)).toBeNull();
    expect(commitWarning("deadbee", null)).toBeNull();
    expect(runUrlWarning("https://github.com/ZoikoGroup/x/pull/3")).toMatch(/isn't the address of a CI run/);
    expect(runUrlWarning(RUN)).toBeNull();
  });

  it("offers the running commit, says where the address is, and refuses filler without a call", async () => {
    svc.amendRulePack.mockResolvedValue(pack());
    const dialog = await openPack();
    fireEvent.click(dialog.getAllByRole("button", { name: /golden-test report/i })[0]);
    const form = within(await screen.findByRole("dialog", { name: /golden/i }));
    expect(form.getByText("GitHub → Actions → the green 'CI — Test Gate' run for the merged pull request → copy the page address.")).toBeInTheDocument();
    click(form, /^Use this/);
    const commit = form.getByLabelText(/^Commit/);
    expect(commit).toHaveValue(SHA);
    expect(form.queryByTestId("commit-warning")).toBeNull();
    type(form.getByLabelText(/^CI run URL/), "https://github.com/x");
    expect(form.getByTestId("ci_run_url-warning")).toBeInTheDocument();
    type(form.getByLabelText(/^Suite/), "test");
    for (const el of form.getAllByRole("spinbutton")) type(el, "0");
    fireEvent.submit(commit.closest("form"));
    expect(await form.findByText(/Suite is only a placeholder \("test"\)/)).toBeInTheDocument();
    expect(svc.amendRulePack).not.toHaveBeenCalled();
    expect(commit).toHaveValue(SHA);
  });
});

describe("164: a pack across several time zones has no start-date step", () => {
  it("says so instead of a step that is never done", async () => {
    const dialog = await openPack();
    expect(dialog.getByTestId("no-start-date")).toHaveTextContent("Start date: not needed. Australia spans several time zones; each company's sale types set their own start date.");
    const bar = dialog.getByTestId("pack-progress");
    expect(bar).not.toHaveTextContent("Start date (optional)");
    for (const step of ["Register", "Validate", "Publish"]) expect(bar).toHaveTextContent(step);
    expect(dialog.queryByRole("button", { name: /start date/i })).toBeNull();
  });
  it("keeps the step for a pack with one time zone", async () => {
    expect(noStartDate(pack({ default_timezone: "Europe/London" }))).toBeNull();
    const dialog = await openPack({ default_timezone: "Europe/London", code: "GB-VAT", markets: [{ jurisdiction_code: "GB", tax_type: "VAT" }] });
    expect(dialog.getByTestId("pack-progress")).toHaveTextContent("Start date (optional)");
  });
});

describe("165: sign before approve", () => {
  const item = (over) => ({ kind: "rule_pack", id: 12, title: `${AU} v3`, summary: `${AU} v3`, sentence: `${AU} version 3`, country_code: "AU", submitted_by: 9,
    submitted_at: "2026-12-28T09:00:00Z", can_approve: false, can_sign: true, reason_if_not: "9 fixtures are not signed yet.",
    fixtures: { total: 9, signed: 0, rejected: 0, pending: 9 }, ...over });

  it("offers Sign the 9 fixtures, which opens the pack at its fixtures", async () => {
    current.user = PUBLISHER;
    svc.listApprovalsInbox.mockImplementation(() => page([item()]));
    svc.listRulePacks.mockImplementation(() => page([pack({ status: "IN_APPROVAL", maker_user_id: 9 })]));
    show("inbox");
    const sign = await screen.findByRole("button", { name: /^Sign the 9 fixtures/ });
    expect(screen.queryByRole("button", { name: /^Review and approve/ })).toBeNull();
    fireEvent.click(sign);
    const dialog = within(await screen.findByRole("dialog"));
    const fixtures = await dialog.findByRole("region", { name: "Fixtures" });
    await waitFor(() => expect(within(fixtures).getByRole("button", { name: /^Fixtures/ })).toHaveFocus());
    expect(within(fixtures).getByRole("button", { name: /^Fixtures/ })).toHaveAttribute("aria-expanded", "true");
  });

  it("shows Review and approve only when approving is possible, and nothing to someone who can do neither", async () => {
    svc.listApprovalsInbox.mockImplementation(() => page([item({ can_approve: true, reason_if_not: null, fixtures: { total: 9, signed: 9, rejected: 0, pending: 0 } }),
      item({ id: 13, summary: "Another pack", can_sign: false })]));
    show("inbox");
    expect(await screen.findAllByRole("button", { name: /^Review and approve/ })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: /^Sign the/ })).toBeNull();
    expect(screen.getAllByRole("button", { name: /^Reject/ })).toHaveLength(1);
  });
});

describe("166: separation of duties is visible", () => {
  const openMarket = async (over, user) => {
    current.user = user;
    svc.listMarketAvailability.mockImplementation(() => page([market(over)]));
    show("availability?open=5");
    return within(await screen.findByRole("dialog"));
  };

  it("names who did what on a market and who can still decide tenant proposals", async () => {
    svc.getTenantDeciders.mockResolvedValue({ ...DECIDERS, you_can: false, not_you: "you published this market" });
    const dialog = await openMarket({ status: "ACTIVE", checker_user_id: 7, publisher_user_id: 7 }, PUBLISHER);
    const box = await dialog.findByTestId("market-duties");
    await waitFor(() => expect(box).toHaveTextContent("Can decide tenant proposals for this market: Tess Approver (tess@example.com), Chen Checker (chen@example.com)"));
    expect(box).toHaveTextContent("Not you: you published this market.");
    expect(svc.getTenantDeciders).toHaveBeenCalledWith(5);
  });

  it.each([["IN_APPROVAL", /^Approve/], ["APPROVED", /^Publish/]])("warns before the decision on a market that is %s, without blocking it", async (status, button) => {
    const dialog = await openMarket({ status }, PUBLISHER);
    fireEvent.click((await dialog.findAllByRole("button", { name: button }))[0]);
    const warning = await screen.findByTestId("market-part-warning");
    expect(warning).toHaveTextContent("After this, you can't approve companies' requests for this market.");
    await waitFor(() => expect(warning).toHaveTextContent("Who still can: Tess Approver (tess@example.com)."));
    expect(warning.closest('[role="dialog"]')).toBeInTheDocument();
  });

  it("warns that nobody is left, and warns in the inbox too", async () => {
    current.user = PUBLISHER;
    svc.getTenantDeciders.mockResolvedValue({ people: [], you_can: true, not_you: null, without_you: [] });
    svc.listApprovalsInbox.mockImplementation(() => page([{ kind: "market_availability", id: 5, title: "GB VAT", summary: "GB VAT", sentence: "GB VAT", submitted_by: 9,
      submitted_at: "2026-12-28T09:00:00Z", can_approve: true, reason_if_not: null }]));
    show("inbox");
    fireEvent.click(await screen.findByRole("button", { name: /^Review and approve/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Continue to approve" }));
    expect(await screen.findByText(/^Who still can: nobody/)).toBeInTheDocument();
  });

  it("names who can still decide a rule pack, and why it is not the maker", async () => {
    const dialog = await openPack({ status: "IN_APPROVAL", maker_user_id: 9 }, { ...REVIEWER, platform_roles: ["tax_reviewer", "tax_publisher"] });
    const box = dialog.getByTestId("pack-duties");
    await waitFor(() => expect(box).toHaveTextContent("Can still sign, approve or publish this version: Chen Checker"));
    expect(box).toHaveTextContent("Not you: you");
    expect(box).toHaveTextContent("Mara Maker (mara@example.com)");
  });
});

// ── Gates: items 167 and 169 to 177 ─────────────────────────────────────

const AU10 = "AU-10: GST Act 1999 (rev 16), captured 20 Dec 2026", AU05 = "AU-05: GSTR 2019/1 (rev 14), captured 19 Dec 2026", AU06 = "AU-06: LCR 2018/1 (rev 15), captured 19 Dec 2026";
const RUN14 = "Regression run 14, 28 Dec 2026, AU-GST-DOMESTIC-SERVICES v3: 0 differences in 12 test cases";
const SIGNED = "AU-GST-DOMESTIC-SERVICES v3 (rule pack 3): 9 of 9 fixtures signed", GOLDEN = "AU-GST-DOMESTIC-SERVICES v3 golden report: 9 passed, 0 failed, commit 47b1d009a1a1";
const GROUPS = [
  { key: "primary_sources", label: "Primary legal sources", items: [AU10] }, { key: "sources", label: "Other sources", items: [AU05, AU06] },
  { key: "rates", label: "Rates", items: [] }, { key: "rule_packs", label: "Rule packs", items: ["AU-GST-DOMESTIC-SERVICES v3 (rule pack 3, active)"] },
  { key: "golden_reports", label: "Golden reports", items: [GOLDEN] }, { key: "fixtures", label: "Fixture signing", items: [SIGNED] },
  { key: "regression", label: "Regression runs", items: [RUN14] }, { key: "exports", label: "Evidence exports", items: [] }];
const auMarket = (over = {}) => market({ jurisdiction_id: 3, jurisdiction_code: "AU", tax_type: "GST", transaction_class: "B2B_SERVICES", status: "PENDING_REVIEW", maker_user_id: null, ...over });
const passed = (evidence_ref) => ({ status: "PASSED", evidence_ref });
const KEYS = GATES.map((g) => g.key);
/** Every gate passed, but 05, which doesn't apply. */
const DONE_GATES = Object.fromEntries(GATES.map((g) => [g.key, g.no === "05" ? { status: "NOT_APPLICABLE", notes: "No provider" } : passed(`Evidence ${g.no} of #4`)]));

const openAmend = async (over, rows = []) => {
  svc.getGateReferences.mockResolvedValue({ groups: GROUPS });
  svc.listMarketAvailability.mockImplementation(() => page([auMarket(over), ...rows]));
  show("availability?open=5");
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.click(await dialog.findByRole("button", { name: /^Amend/ }));
  await waitFor(() => expect(svc.getGateReferences).toHaveBeenCalledWith("AU"));
  return within((await screen.findAllByRole("dialog")).at(-1));
};
const pickerOf = async (form, no) => { click(form, `Insert reference for gate ${no}`); return within(await form.findByRole("group", { name: `References for gate ${no}` })); };
const evidence = (form, no) => form.getAllByLabelText("Evidence ref")[Number(no) - 1];

describe("167, 170 to 172: insert references as gate evidence", () => {
  it.each([["01", ["Primary legal sources"]], ["02", ["Primary legal sources", "Other sources"]], ["03", ["Regression runs", "Golden reports"]],
    ["04", ["Fixture signing", "Golden reports"]], ["06", []], ["07", ["This draft"]]])("gate %s offers first what it is about", (no, first) => {
    const { fits, others } = groupsFor(no, GROUPS, auMarket());
    expect(fits.map((g) => g.label)).toEqual(first);
    expect([...fits, ...others].every((g) => g.items.length)).toBe(true);
    expect(others.some((g) => fits.includes(g))).toBe(false);
  });

  it("puts several sources into one reference, and shows what is already chosen", async () => {
    const form = await openAmend();
    let pick = await pickerOf(form, "02");
    expect(pick.getAllByRole("group").map((g) => g.querySelector("legend").textContent)).toEqual(
      ["Primary legal sources", "Other sources", "Rule packs", "Golden reports", "Fixture signing", "Regression runs"]);
    for (const name of [AU05, AU10, AU06]) fireEvent.click(pick.getByRole("checkbox", { name }));
    click(pick, "Insert 3 references");
    expect(evidence(form, "02")).toHaveValue(`${AU10}; ${AU05}; ${AU06}`);
    pick = await pickerOf(form, "02");
    expect(pick.getByRole("checkbox", { name: AU05 })).toBeChecked();
    fireEvent.click(pick.getByRole("checkbox", { name: AU05 }));
    click(pick, "Insert 2 references");
    expect(evidence(form, "02")).toHaveValue(`${AU10}; ${AU06}`);
  });

  it("offers regression runs for gate 03", async () => {
    const form = await openAmend();
    const pick = await pickerOf(form, "03");
    fireEvent.click(pick.getByRole("checkbox", { name: RUN14 }));
    click(pick, "Insert");
    expect(evidence(form, "03")).toHaveValue(RUN14);
  });

  it("keeps what a person typed, and tells apart references that start the same", () => {
    expect(joinReferences("Contract 7; A 1", ["A 1", "A 1 b"], ["A 1 b"])).toBe("Contract 7; A 1 b");
    expect(joinReferences("A 1 b", ["A 1", "A 1 b"], [])).toBe("");
    expect(joinReferences(null, ["A"], ["A"])).toBe("A");
  });

  it("refuses more text than the field holds", async () => {
    const long = ["x", "y"].map((c) => c.repeat(600));
    svc.getGateReferences.mockResolvedValue({ groups: [{ key: "sources", label: "Other sources", items: long }] });
    svc.listMarketAvailability.mockImplementation(() => page([auMarket()]));
    show("availability?open=5");
    fireEvent.click(await within(await screen.findByRole("dialog")).findByRole("button", { name: /^Amend/ }));
    const form = within((await screen.findAllByRole("dialog")).at(-1));
    await waitFor(() => expect(svc.getGateReferences).toHaveBeenCalled());
    const pick = await pickerOf(form, "02");
    for (const box of pick.getAllByRole("checkbox")) fireEvent.click(box);
    expect(pick.getByRole("alert")).toHaveTextContent("the field holds 1000");
    expect(pick.getByRole("button", { name: "Insert 2 references" })).toBeDisabled();
  });

  it("gate 06 exports the evidence and refers to it", async () => {
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() }));
    svc.getEvidenceBundle.mockResolvedValue({ generated_at: "2026-12-29T09:00:00Z", bundle_sha256: "f".repeat(64) });
    const form = await openAmend();
    fireEvent.click(await form.findByRole("button", { name: "Export evidence now" }));
    await waitFor(() => expect(evidence(form, "06").value).toMatch(/^Evidence export of market availability 5, 29 Dec 2026, SHA-256 f{12}$/));
    expect(svc.getEvidenceBundle).toHaveBeenCalledWith("market_availability", 5, "json");
    vi.unstubAllGlobals();
  });

  it("asks a new draft for its jurisdiction first, and gate 07 to be saved first", async () => {
    show("availability");
    fireEvent.click((await screen.findAllByRole("button", { name: "Draft availability" }))[0]);
    const form = within(await screen.findByRole("dialog"));
    expect(form.getByText(/^Save the draft first to get its number\./)).toBeInTheDocument();
    click(form, "Insert reference for gate 01");
    expect(form.getByText(/^Choose the jurisdiction first/)).toBeInTheDocument();
    expect(svc.getGateReferences).not.toHaveBeenCalled();
  });
});

describe("169: no browser suggestions", () => {
  it("every text field of the Tax Control Center switches autofill off", () => {
    const files = import.meta.glob("./*.jsx", { query: "?raw", import: "default", eager: true });
    const open = [];
    for (const [file, text] of Object.entries(files)) {
      if (file.includes(".test.")) continue;
      for (const m of text.matchAll(/<(?:input|textarea)\b/g)) {
        const tag = text.slice(m.index, m.index + 700).split(/\/>|<\//)[0];
        if (!/type="(checkbox|radio|file)"/.test(tag) && !/autoComplete="(off|one-time-code)"/.test(tag)) open.push(`${file}: ${tag.slice(0, 60)}`);
      }
    }
    expect(Object.keys(files).length).toBeGreaterThan(30);
    expect(open).toEqual([]);
  });
});

describe("173: examples of the market's own country", () => {
  it("shows Australian ones for Australia, British ones for the UK and neutral ones elsewhere", async () => {
    const all = (code) => GATES.map((g) => gateExample(g, code)).join(" | ");
    expect(all("AU")).not.toMatch(/VATA|UK-|GB/);
    expect(all("AU-NSW")).toBe(all("AU"));
    expect(all("GB")).toMatch(/VATA 1994/);
    for (const other of ["FR", undefined]) expect(all(other)).not.toMatch(/VATA|UK-|GB|AU/);
    const form = await openAmend();
    expect(evidence(form, "01").placeholder).toMatch(/^e\.g\. AU-10/);
  });
});

describe("174: gate 07 in one click", () => {
  const own = "Market availability #5, AU GST, services to businesses";
  it("fills in the number of the saved draft, without Amend", async () => {
    svc.listMarketAvailability.mockImplementation(() => page([auMarket()]));
    svc.amendAvailability.mockResolvedValue(auMarket({ gates: { [KEYS[6]]: passed(own) } }));
    show("availability?open=5");
    const offer = await screen.findByTestId("fill-gate-07");
    expect(offer).toHaveTextContent(own);
    click(within(offer), "Mark gate 07 passed with it");
    await waitFor(() => expect(svc.amendAvailability).toHaveBeenCalledWith(5, { gates: { [KEYS[6]]: passed(own) } }));
    await waitFor(() => expect(screen.queryByTestId("fill-gate-07")).toBeNull());
  });
  it.each([["the gate has its evidence", REVIEWER, { gates: { [KEYS[6]]: passed("Market availability #5") } }], ["it was submitted", REVIEWER, { status: "IN_APPROVAL" }],
    ["the person can't prepare markets", PUBLISHER, {}]])("isn't offered when %s", async (_, user, over) => {
    current.user = user;
    svc.listMarketAvailability.mockImplementation(() => page([auMarket(over)]));
    show("availability?open=5");
    await screen.findByTestId("market-duties");
    expect(screen.queryByTestId("fill-gate-07")).toBeNull();
  });
});

describe("175: copy the gates of another sale type", () => {
  it("copies gates 01 to 06 of a market of the same country, and never gate 07", async () => {
    const rows = [auMarket({ id: 4, transaction_class: "B2C_SERVICES", status: "ACTIVE", gates: DONE_GATES }), market({ id: 1, gates: DONE_GATES }), auMarket({ id: 3, status: "REJECTED", gates: DONE_GATES })];
    svc.amendAvailability.mockResolvedValue(auMarket());
    const form = await openAmend({}, rows);
    const from = form.getByLabelText("Copy gates from another market of this country");
    expect(within(from).getAllByRole("option").map((o) => o.textContent)).toEqual(["Choose a market…", "#4 AU GST, services to consumers (6 of 6 required · 1 not applicable)"]);
    type(from, "4");
    click(form, "Copy gates");
    expect(evidence(form, "02")).toHaveValue("Evidence 02 of #4");
    expect(evidence(form, "07")).toHaveValue("");
    expect(form.getAllByLabelText("Status")[6]).toHaveValue("NOT_STARTED");
    expect(form.getByText(/^Copied gates 01 to 06 from #4\./)).toBeInTheDocument();
    expect(svc.amendAvailability).not.toHaveBeenCalled();                                  // nothing is saved, validated or sent on
    click(form, "Save changes");
    await waitFor(() => expect(svc.amendAvailability).toHaveBeenCalledTimes(1));
    expect(svc.availabilityAction).not.toHaveBeenCalled();
    expect(copiedGates(DONE_GATES)[KEYS[4]]).toEqual({ status: "NOT_APPLICABLE", evidence_ref: "", notes: "No provider" });
  });
  it("sends an emptied evidence text as empty, so that the old one doesn't stay", async () => {
    svc.amendAvailability.mockResolvedValue(auMarket());
    const form = await openAmend({ gates: { [KEYS[0]]: { status: "NOT_STARTED", evidence_ref: "AU-10 rev 19" } } });
    type(evidence(form, "01"), "");
    click(form, "Save changes");
    await waitFor(() => expect(svc.amendAvailability).toHaveBeenCalled());
    expect(svc.amendAvailability.mock.calls[0][1].gates[KEYS[0]]).toEqual({ status: "NOT_STARTED", evidence_ref: null });
  });
});

describe("176: a gate that cites a source without evidence", () => {
  it("says so at the gate, in the draft and to the approver", async () => {
    const gate_warnings = [{ gate: KEYS[0], message: "cites AU-10 rev 19, which has no captured evidence", refused: true }, { gate: KEYS[2], message: "cites AU-05 rev 3, which is retired", refused: false }];
    svc.listMarketAvailability.mockImplementation(() => page([auMarket({ gate_warnings, status: "VALIDATION_FAILED",
      validation_errors: [`Gate ${KEYS[0]} cites AU-10 rev 19, which has no captured evidence.`] })]));
    show("availability?open=5");
    expect(await screen.findByTestId("gate-warning-01")).toHaveTextContent("This gate cites AU-10 rev 19, which has no captured evidence. The market can't be validated until you choose another source with Amend.");
    expect(screen.getByTestId("gate-warning-03")).toHaveTextContent("This gate cites AU-05 rev 3, which is retired. Check it before you go on.");
    expect(screen.getByText(/^Gate 01 \(Legal authority and usage rights\) cites AU-10 rev 19.*Fix it with Amend, under Launch gates: use Insert reference/)).toBeInTheDocument();
  });
});

describe("177: what a complete market counts", () => {
  it("doesn't wait for a gate that is not applicable", async () => {
    expect(gateCount("NATIVE_RULEPACK_APPROVED", DONE_GATES).text).toBe("6 of 6 required · 1 not applicable");
    expect(gateCount("PROVIDER_APPROVED", DONE_GATES).text).toBe("6 of 7 required");       // gate 05 can't be waived there
    expect(gateCount("NATIVE_RULEPACK_APPROVED", {}).text).toBe("0 of 7 required");
    svc.listMarketAvailability.mockImplementation(() => page([auMarket({ gates: DONE_GATES })]));
    show("availability");
    expect(await screen.findByText("6 of 6 required · 1 not applicable")).toBeInTheDocument();
  });
});

describe("168: signed fixtures on one line", () => {
  it("shows who and when, and the reason only on request", async () => {
    review.getPackFixtures.mockResolvedValue({ fixtures: [FIXTURE], decisions: [{ fixture_id: "DRAFT-AU-001", decision: "signed", actor_id: 7, actor_label: "Chen (chen@example.com)",
      at: "2026-12-28T10:00:00Z", reason: "Recomputed by hand" }] });
    const dialog = await openPack({ status: "IN_APPROVAL", maker_user_id: 9 }, PUBLISHER, "?open=12&section=fixtures");
    const line = await dialog.findByTestId("decision-DRAFT-AU-001");
    expect(line).toHaveTextContent(/^Signed by Chen \(chen@example.com\) · 28 Dec 2026/);
    expect(line).not.toHaveTextContent("Recomputed by hand");
    click(within(line), "Show the reason for DRAFT-AU-001");
    expect(line).toHaveTextContent("Reason: Recomputed by hand");
    click(within(line), "Hide the reason for DRAFT-AU-001");
    expect(line).not.toHaveTextContent("Recomputed by hand");
  });
});
