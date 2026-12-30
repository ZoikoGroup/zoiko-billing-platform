import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { axe } from "../../test/a11y";

// Items 143 to 160 (29 Dec 2026): every Tax Control Center page is clear, guided and works on a phone.
vi.setConfig({ testTimeout: 20000 });

const { svc, current } = vi.hoisted(() => {
  const empty = () => Promise.resolve({ items: [], next_cursor: null });
  const cache = {};
  return { current: { user: null }, svc: new Proxy(cache, { get: (o, k) => (o[k] ||= vi.fn(empty)) }) };
});
vi.mock("../../service/reasonHelpService", () => ({ getReasonHelp: vi.fn().mockResolvedValue({ suggestion: "Checked: AU-GST standard rate 10% from 1 July 2000, source AU-10.", token: "t.s", recent: [] }) }));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("../../service/mfaSettings", () => ({ useMfaSettings: () => ({ tenantEnabled: true, staffRequired: false, loaded: true }), loadMfaSettings: vi.fn(), resetMfaSettings: vi.fn() }));
vi.mock("./taxRegistryService", async (importOriginal) => {
  const real = await importOriginal();
  return { ...Object.fromEntries(Object.keys(real).map((k) => [k, (...a) => svc[k](...a)])), fetchAllPages: real.fetchAllPages };
});

import TaxControlCenterPage from "./TaxControlCenterPage";
import { resetPeopleCache, TaxTable } from "./shared";
import { GuideBar, GuideLayout, STEP_CARDS, StickyBar, StickyFooter } from "./guide";
import { regressionSummary } from "./plainText";
import { sortRows } from "./sorting";
import { isLegislationUrl, tierWarning } from "./sourceRules";

const page = (items) => Promise.resolve({ items, next_cursor: null });
const show = (path) => render(
  <MemoryRouter initialEntries={[`/super-admin/tax/${path}`]}>
    <Routes><Route path="/super-admin/tax/:section" element={<TaxControlCenterPage />} /></Routes>
  </MemoryRouter>,
);
const PEOPLE = [
  { id: 9, name: "Mara Maker", email: "mara@example.com", platform_role: "TAX_REVIEWER", platform_roles: ["TAX_REVIEWER"], active: true },
  { id: 7, name: "Chen Checker", email: "chen@example.com", platform_role: "TAX_PUBLISHER", platform_roles: ["TAX_PUBLISHER"], active: true },
];
const REVIEWER = { id: 9, role: "super_admin", platform_role: "tax_reviewer" };
const PUBLISHER = { id: 7, role: "super_admin", platform_role: "tax_publisher" };
const AUTHORITIES = [{ id: 1, code: "AU-LEG", name: "Australian Parliament" }, { id: 2, code: "AU-ATO", name: "Australian Taxation Office" }];
const source = (over = {}) => ({ id: 19, authority_id: 1, authority: "Australian Parliament", handoff_ref: "AU-10", title: "GST Act 1999", country_code: "AU",
  source_tier: "PRIMARY_LEGAL_INSTRUMENT", acquisition_method: "OFFICIAL_PUBLICATION", permanent_url: "https://www.legislation.gov.au/x", citation: "s 9-70",
  language: "en", evidence_status: "NOT_CAPTURED", redistribution_permission: "UNKNOWN", sha256: null, created_at: "2026-12-01T09:00:00Z", ...over });
const captured = (over = {}) => source({ evidence_status: "CAPTURED", redistribution_permission: "PERMITTED", sha256: "ab".repeat(32), artifact_size_bytes: 1234567,
  artifact_filename: "AU-10 GST Act.pdf", artifact_media_type: "application/pdf", reviewed_by: "Mara Maker", retrieved_at: "2026-12-20T09:00:00Z", ...over });
const rate = (over = {}) => ({ id: 36, origin: "MANUAL", component_id: 1, component_code: "AU-GST", component_name: "Australian GST", tax_code: "STANDARD", tax_code_name: "Standard rate",
  product_scope: "GENERAL", rate_kind: "STANDARD", rate_percent: "10.000000", valid_from: "2000-07-01", valid_to: null, owner: "Mara Maker", source_revision_id: 19,
  source: { id: 19, handoff_ref: "AU-10", title: "GST Act 1999" }, status: "IN_APPROVAL", country_code: "AU", maker_user_id: 9, created_by_user_id: 9,
  created_at: "2026-12-20T09:00:00Z", ...over });
const inboxItem = (over = {}) => ({ kind: "staged_rate", id: 36, title: "AU-GST STANDARD", summary: "AU-GST STANDARD · 10%", country_code: "AU",
  sentence: "AU-GST standard rate 10% from 1 July 2000, source AU-10", submitted_by: 9, submitted_at: "2026-12-28T09:00:00Z", reason: "Rate as in the Act",
  can_approve: true, reason_if_not: null, ...over });
const REPORT = { id: 1, cases: 3, unchanged: 1, new_cases: [], fixture_sets: ["au"], generated_at: "2026-12-28T09:00:00Z",
  changed: ["A", "B"].map((c) => ({ case: c, before: { tax: null, lines: [] }, after: { tax: "10.00", lines: [{ rate: "10" }] } })) };

beforeEach(() => {
  current.user = REVIEWER;
  vi.clearAllMocks();
  svc.listTaxPeople.mockImplementation(() => page(PEOPLE));
  svc.listAuthorities.mockImplementation(() => page(AUTHORITIES));
  svc.listComponents.mockImplementation(() => page([{ id: 1, code: "AU-GST", name: "Australian GST", jurisdiction_code: "AU", tax_type: "GST" }]));
  svc.getRegression.mockResolvedValue({ report: null, current_problem: "no regression report has been run" });
  svc.getRetroPreview.mockResolvedValue({ retroactive: false, preview: null, current_problem: null });
  svc.getStagedRateComparison.mockImplementation(() => Promise.resolve({ staged: rate(), component: { code: "AU-GST", tax_type: "GST", jurisdiction_code: "AU" },
    superseded: null, overlapping_active: [], active_for_key: [], errors: [], conflicts: [], warnings: [] }));
  svc.listApprovalsInbox.mockImplementation(() => page([inboxItem()]));
  svc.listSourceRevisions.mockImplementation(() => page([]));
  svc.listStagedRates.mockImplementation(() => page([]));
  resetPeopleCache();
});
afterEach(() => { cleanup(); localStorage.clear(); vi.unstubAllGlobals(); });
const phone = (width = 390) => vi.stubGlobal("matchMedia", (q) => {
  const max = /max-width:\s*([\d.]+)px/.exec(q);
  return { matches: Boolean(max) && width <= Number(max[1]), media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} };
});
const type = (field, value) => fireEvent.change(field, { target: { value } });

describe("sorting by a column heading (item 159)", () => {
  const rows = [{ id: 1, name: "beta", at: "2026-01-02", pct: 5, status: "ACTIVE" }, { id: 2, name: null, at: null, pct: null, status: "PENDING_REVIEW" },
                { id: 3, name: "Alpha", at: "2026-03-01", pct: 20, status: "IN_APPROVAL" }];
  const ids = (key, sort, reversed) => sortRows(rows, { key, sort }, reversed).map((r) => r.id);
  it("text A to Z, dates newest first, numbers highest first, status by lifecycle; 'Not set' always last", () => {
    expect([ids("name", "text"), ids("name", "text", true)]).toEqual([[3, 1, 2], [1, 3, 2]]);
    expect([ids("at", "date"), ids("at", "date", true)]).toEqual([[3, 1, 2], [1, 3, 2]]);
    expect([ids("pct", "number"), ids("pct", "number", true)]).toEqual([[3, 1, 2], [1, 3, 2]]);
    expect([ids("status", "status"), ids("status", "status", true)]).toEqual([[2, 3, 1], [1, 3, 2]]);
  });

  const columns = [{ key: "name", label: "Name", sort: "text" }, { key: "pct", label: "Rate", sort: "number" }, { key: "note", label: "Note" }];
  const table = () => render(<TaxTable caption="T" sortName="t" columns={columns} rows={rows} />);
  const order = () => screen.getAllByRole("row").slice(1).map((r) => within(r).getAllByRole("cell")[0].textContent);
  it("one click sorts, the next reverses, aria-sort and the arrow follow, and the choice is remembered", () => {
    table();
    expect(order()[0]).toBe("beta");                                     // untouched: the order it came in
    const name = () => screen.getByRole("columnheader", { name: /Name/ });
    expect(name()).toHaveAttribute("aria-sort", "none");
    const button = within(name()).getByRole("button");                    // a real button: Enter and Space work
    expect(button.tagName).toBe("BUTTON");
    fireEvent.click(button);
    expect(order().slice(0, 2)).toEqual(["Alpha", "beta"]);
    expect(name()).toHaveAttribute("aria-sort", "ascending");
    expect(name()).toHaveTextContent("▲");
    fireEvent.click(within(name()).getByRole("button"));
    expect(order().slice(0, 2)).toEqual(["beta", "Alpha"]);
    expect(name()).toHaveAttribute("aria-sort", "descending");
    expect(name()).toHaveTextContent("▼");
    expect(within(screen.getByRole("columnheader", { name: "Note" })).queryByRole("button")).toBeNull();
    cleanup();
    table();
    expect(name()).toHaveAttribute("aria-sort", "descending");
    expect(order().slice(0, 2)).toEqual(["beta", "Alpha"]);
  });

  it("still sorts when the browser refuses to store the choice", () => {
    const refuse = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("denied"); });
    table();
    fireEvent.click(within(screen.getByRole("columnheader", { name: /Name/ })).getByRole("button"));
    expect(order()[0]).toBe("Alpha");
    refuse.mockRestore();
  });
});

describe("pinned bars (item 143)", () => {
  it("are opaque, have a border and lie above the content; the panel keeps room for them when it scrolls to something", () => {
    const { container } = render(<div style={{ overflowY: "auto" }} data-testid="scroller"><StickyBar data-testid="bar">Steps</StickyBar><StickyFooter data-testid="foot">Do it</StickyFooter></div>);
    for (const id of ["bar", "foot"]) expect(screen.getByTestId(id).className).toMatch(/\bbg-white\b.*dark:bg-slate-900\b/);
    expect(screen.getByTestId("bar").className).toMatch(/border-b.*sm:sticky.*sm:z-20/);
    expect(container.querySelector(".bg-white\\/80, .backdrop-blur")).toBeNull();
  });
  it("leaves room for the app's top bar while the Tax Control Center is open", async () => {
    const { unmount } = show("sources");
    await screen.findByRole("heading", { name: "Source register" });
    expect(document.documentElement.style.scrollPaddingTop).toBe("81px");
    unmount();
    expect(document.documentElement.style.scrollPaddingTop).toBe("");
  });
});

describe("the step bar (item 144)", () => {
  const bar = (user, version = rate(), more = {}) => render(
    <GuideLayout footerTestId="foot"><GuideBar steps={["Submit", "Approve", "Publish"]} current={1} label="Steps" version={version} user={user} done={{ 0: { by: "Mara Maker", at: "2026-12-28T09:00:00Z" } }}
              next={{ what: "Approve it.", role: "checker" }} actions={[{ key: "approve", label: "Approve", variant: "primary", help: "Records your approval.", onClick: () => {} }]} {...more} /></GuideLayout>);
  it("shows the step, who did the last one, and 'You' to the person who can do it", async () => {
    bar(PUBLISHER);
    expect(within(screen.getByRole("list", { name: "Steps" })).getByText("Approve").closest("li")).toHaveAttribute("aria-current", "step");
    expect(screen.getByTestId("done-steps")).toHaveTextContent(/Submit by Mara Maker, 28 Dec 2026/);
    expect(await screen.findByText("You")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve" })).toHaveAttribute("title", "Records your approval.");
  });
  it("tells the maker why they can't, and names who can", async () => {
    bar({ ...PUBLISHER, id: 9 });
    const who = screen.getByTestId("who-can");
    await waitFor(() => expect(who).toHaveTextContent(/Chen Checker/));
    expect(who).toHaveTextContent(/You can't do this step\./);
  });

  it("keeps the next step, who can do it, its button and any error in one bar pinned to the bottom (item 161)", async () => {
    bar({ ...PUBLISHER, id: 9 }, rate(), { error: "The server said no." });
    const foot = screen.getByTestId("foot");
    expect(foot.className).toMatch(/sticky -bottom-4/);
    expect(foot).toHaveTextContent("Next: Approve it.");
    await waitFor(() => expect(foot).toHaveTextContent("Who can: A Tax Publisher who didn't make it: Chen Checker (chen@example.com)"));
    expect(within(foot).getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(within(foot).getByRole("alert")).toHaveTextContent("The server said no.");
  });

  it("each step opens a card by pointing, tapping or Enter: what it does, who, whether it is done and what it unlocks (item 161)", async () => {
    const { container } = bar(PUBLISHER, rate(), { cards: STEP_CARDS.availability.slice(2) });
    const [submit, approve, publish] = within(screen.getByRole("list", { name: "Steps" })).getAllByRole("button");
    fireEvent.mouseEnter(submit);
    const card = () => screen.getByTestId("step-card");
    expect(card()).toHaveTextContent("Step 1 of 3: Submit");
    expect(card()).toHaveTextContent(/Status: Done by Mara Maker, 28 Dec 2026/);
    expect(card()).toHaveTextContent("What it unlocks: Approve or reject.");
    fireEvent.mouseEnter(approve);
    expect(card()).toHaveTextContent("Status: This is the step to do now");
    expect(card()).toHaveTextContent("Who can do it: You");
    fireEvent.mouseLeave(screen.getByRole("list", { name: "Steps" }).parentElement);
    expect(screen.queryByTestId("step-card")).toBeNull();
    fireEvent.click(publish);                                                      // a tap, or Enter on the focused step
    expect(card()).toHaveTextContent("Status: Waits for the steps before it");
    expect(publish).toHaveAttribute("aria-expanded", "true");
    expect(await axe(container)).toHaveNoViolations();
    fireEvent.keyDown(publish, { key: "Escape" });
    expect(screen.queryByTestId("step-card")).toBeNull();
    fireEvent.click(publish);
    fireEvent.click(publish);
    expect(screen.queryByTestId("step-card")).toBeNull();
  });

  it("the toast after Submit names the next step and who does it, and its link finds the item in the inbox (item 161)", async () => {
    svc.stagedRateAction.mockResolvedValue(rate());
    const dialog = await at({ status: "VALIDATED" }, REVIEWER, true);
    await waitFor(() => expect(dialog.querySelector("[data-main]")).toHaveTextContent("Submit for approval"));
    fireEvent.click(dialog.querySelector("[data-main]"));
    type(await screen.findByLabelText(/^Reason/), "Rate as in the Act");
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));
    const toast = await screen.findByText(/^Submitted\. Next: Approve or reject it\. Who: a Tax Publisher who didn't make it\./);
    const link = within(toast).getByRole("link", { name: "Open in Approvals inbox" });
    expect(link).toHaveAttribute("href", "/super-admin/tax/inbox?item=staged_rate-36");
    cleanup();
    current.user = PUBLISHER;
    show("inbox?item=staged_rate-36");
    expect(await screen.findByRole("dialog", { name: /^Review:/ })).toBeInTheDocument();
  });

  it.each(Object.entries(STEP_CARDS))("%s: every step has a card", (kind, cards) => {
    expect(cards.every((c) => c.does && c.unlocks && ["maker", "checker", "either"].includes(c.role))).toBe(true);
    expect(cards).toHaveLength({ rate: 7, availability: 5, pack: 9, codes: 5, source: 4 }[kind]);
  });

  const at = async (over, user, retro) => {
    cleanup();
    current.user = user;
    const r = rate(over);
    svc.listStagedRates.mockImplementation(() => page([r]));
    svc.getStagedRateComparison.mockImplementation(() => Promise.resolve({ staged: r, component: { code: "AU-GST", tax_type: "GST" }, superseded: null, overlapping_active: [],
      active_for_key: [], errors: [], conflicts: [], warnings: [] }));
    svc.getRegression.mockResolvedValue(retro ? { report: REPORT, current_problem: null } : { report: null, current_problem: "none" });
    show("rates");
    fireEvent.click(await screen.findByRole("button", { name: /^Open .*#36$/ }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByTestId("who-can");
    return dialog;
  };
  it.each([
    ["PENDING_REVIEW", false, REVIEWER, "Validate"],
    ["VALIDATED", true, REVIEWER, "Submit for approval"],
    ["IN_APPROVAL", true, PUBLISHER, "Approve"],
    ["APPROVED", true, PUBLISHER, "Publish"],
  ])("a rate that is %s has one main button, for the right person", async (status, regressed, user, label) => {
    const dialog = await at({ status }, user, regressed);
    await waitFor(() => expect(dialog.querySelectorAll("[data-main]")).toHaveLength(1));
    await waitFor(() => expect(dialog.querySelector("[data-main]")).toHaveTextContent(label));
    await waitFor(() => expect(within(dialog).getByTestId("who-can")).toHaveTextContent("Who can do this: You"));
  });
});

describe("source register (items 147 to 150)", () => {
  const openForm = async () => {
    show("sources");
    fireEvent.click(await screen.findByRole("button", { name: "Register source" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByRole("option", { name: "AU-LEG — Australian Parliament" });
    return dialog;
  };
  it("defaults to the law for a parliament, warns about guidance on a legislation site, and does not block", async () => {
    const dialog = await openForm();
    const tier = within(dialog).getByLabelText(/^Source tier/);
    type(tier, "official_guidance");
    type(within(dialog).getByLabelText(/^Authority/), "1");
    expect(tier).toHaveValue("primary_legal_instrument");
    type(tier, "official_guidance");
    expect(within(dialog).queryByTestId("tier-warning")).toBeNull();
    type(within(dialog).getByLabelText(/^Permanent URL/), "https://www.legislation.gov.au/C2004A00446");
    expect(within(dialog).getByTestId("tier-warning")).toHaveTextContent(/Primary legal instrument/);
    expect(within(dialog).getByRole("button", { name: "Review" })).toBeEnabled();
    expect([isLegislationUrl("https://www.legislation.gov.uk/x"), isLegislationUrl("https://www.ato.gov.au/legislation"), tierWarning("PRIMARY_LEGAL_INSTRUMENT", "https://www.legislation.gov.au")])
      .toEqual([true, false, null]);
  });

  it("asks to check everything before it registers, and going back keeps what was typed", async () => {
    svc.listSourceRevisions.mockImplementation(() => page([source()]));
    svc.registerSourceRevision.mockResolvedValue(source({ id: 20 }));
    const dialog = await openForm();
    type(within(dialog).getByLabelText(/^Authority/), "1");
    type(within(dialog).getByLabelText(/^Handoff ref/), "au-10");
    expect(within(dialog).getByTestId("ref-warning")).toHaveTextContent("AU-10 is already used by #19 (GST Act 1999).");
    type(within(dialog).getByLabelText(/^Permanent URL/), "https://www.legislation.gov.au/y");
    type(within(dialog).getByLabelText(/^Title/), "GST Regulations");
    type(within(dialog).getByLabelText(/^Citation/), "r 1");
    fireEvent.submit(dialog.querySelector("form"));
    expect(within(dialog).getByTestId("register-review")).toHaveTextContent("You are registering: au-10 · Australian Parliament · Primary legal instrument · https://www.legislation.gov.au/y. Correct?");
    expect(svc.registerSourceRevision).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Go back and correct it" }));
    expect(within(dialog).getByLabelText(/^Title/)).toHaveValue("GST Regulations");
    fireEvent.submit(dialog.querySelector("form"));
    fireEvent.submit(dialog.querySelector("form"));
    await waitFor(() => expect(svc.registerSourceRevision).toHaveBeenCalledTimes(1));
  });

  const panel = async (s, list = [s]) => {
    svc.listSourceRevisions.mockImplementation(() => page(list));
    show("sources");
    fireEvent.click((await screen.findAllByRole("button", { name: `Open ${s.title}` }))[0]);
    return screen.findByRole("dialog");
  };
  it("retires a source without evidence for a reason, and hides it until 'Show retired'", async () => {
    const retired = source({ retirement: { by: "Mara Maker", at: "2026-12-29T09:00:00Z", reason: "Wrong authority chosen" } });
    svc.retireSource.mockImplementation(async () => { svc.listSourceRevisions.mockImplementation(() => page([retired])); return retired; });
    const dialog = await panel(source());
    fireEvent.click(within(dialog).getByRole("button", { name: "Retire (no evidence yet)" }));
    const ask = await screen.findByRole("dialog", { name: "Retire this source" });
    type(within(ask).getByLabelText(/^Reason/), "short");
    fireEvent.click(within(ask).getByRole("button", { name: "Retire" }));
    expect(svc.retireSource).not.toHaveBeenCalled();
    type(within(ask).getByLabelText(/^Reason/), "Wrong authority chosen");
    fireEvent.click(within(ask).getByRole("button", { name: "Retire" }));
    await waitFor(() => expect(svc.retireSource).toHaveBeenCalledWith(19, "Wrong authority chosen"));
    expect(await screen.findByTestId("retired-note")).toHaveTextContent("Wrong authority chosen");
    fireEvent.keyDown(document.activeElement, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByRole("button", { name: "Open GST Act 1999" })).toBeNull();
    fireEvent.click(screen.getByLabelText(/^Show retired/));
    expect(within(screen.getByRole("table")).getByText("Retired")).toBeInTheDocument();
  });

  it("offers no retire once evidence is captured, and marks both sources that share a ref", async () => {
    const dialog = await panel(captured(), [captured(), source({ id: 20, title: "GST Act copy" })]);
    expect(within(dialog).queryByRole("button", { name: /^Retire/ })).toBeNull();
    expect(within(dialog).getByTestId("ref-warning")).toHaveTextContent("#20 (GST Act copy)");
    expect(screen.getAllByTestId("duplicate-ref").map((e) => e.textContent)).toEqual(["AU-10 is also used by #20", "AU-10 is also used by #19"]);
  });

  it.each([[true, "Matches"], [false, "Doesn't match"]])("compares a pasted SHA-256: %s", async (matches, words) => {
    svc.compareSourceSha256.mockResolvedValue(captured({ sha256_check: { by: "Chen Checker", at: "2026-12-29T09:00:00Z", matches } }));
    const dialog = await panel(captured());
    expect(dialog).toHaveTextContent(/1,234,567 bytes/);
    expect(dialog).toHaveTextContent(/AU-10 GST Act\.pdf/);
    type(within(dialog).getByLabelText("Expected SHA-256"), "ab".repeat(32));
    fireEvent.click(within(dialog).getByRole("button", { name: "Compare" }));
    await waitFor(() => expect(svc.compareSourceSha256).toHaveBeenCalledWith(19, "ab".repeat(32)));
    await waitFor(() => expect(within(dialog).getByTestId("sha-result")).toHaveTextContent(`${words}:`));
    expect(within(dialog).getByTestId("sha-result")).toHaveTextContent("Compared by Chen Checker, 29 Dec 2026");
    expect(await axe(dialog)).toHaveNoViolations();
  });
});

describe("results in plain words (items 146 and 160)", () => {
  it("explains a first rate as expected and any other result as worth a check", () => {
    expect(regressionSummary(REPORT, { rate: "10", tax: "GST" })).toEqual({ unexpected: false,
      text: "2 test cases will change from 'no tax worked out' to 10% GST, 1 unchanged. This is expected for a first rate." });
    expect(regressionSummary(REPORT, { rate: "12", tax: "GST" }).unexpected).toBe(true);
  });

  const review = async (retro) => {
    current.user = PUBLISHER;
    svc.getRegression.mockResolvedValue({ report: REPORT, current_problem: null });
    svc.getRetroPreview.mockResolvedValue(retro);
    show("inbox");
    fireEvent.click(await screen.findByRole("button", { name: /^Review and approve/ }));
    return screen.findByRole("dialog", { name: /^Review:/ });
  };
  it("the review has one state for the preview: reviewed, and what it found", async () => {
    const dialog = await review({ retroactive: true, current_problem: null, preview: { basis_label: "Issued invoices", range_from: "2000-07-01", range_to: "2026-12-28",
      created_at: "2026-12-28T09:00:00Z", aggregates: { documents: 0, organizations_affected: 0, by_status: {}, per_currency: {} } } });
    const preview = await within(dialog).findByRole("group", { name: "Retroactive analysis preview" });
    expect(within(preview).getByText("Preview reviewed")).toBeInTheDocument();
    await waitFor(() => expect(within(preview).getByTestId("preview-summary")).toHaveTextContent("2 past test cases change from no tax to 10%. No real invoices affected."));
    expect(within(dialog).queryByText(/Regression report needed/)).toBeNull();
  });
  it("or not run: what to run, and who can", async () => {
    const dialog = await review({ retroactive: true, preview: null, current_problem: "no retroactive analysis preview has been run" });
    const preview = await within(dialog).findByRole("group", { name: "Retroactive analysis preview" });
    expect(preview).toHaveTextContent(/Run it with "Run preview"\. A Tax Reviewer or a Tax Publisher can do this\./);
    expect(within(preview).queryByText(/Regression report needed|Preview reviewed/)).toBeNull();
  });
});

describe("approvals inbox (items 154 and 155)", () => {
  it("says what is approved in one sentence, suggests a reason to edit, and says what comes next", async () => {
    current.user = PUBLISHER;
    svc.approveInboxItem.mockResolvedValue({ id: 36, status: "APPROVED" });
    show("inbox");
    expect(await screen.findByTestId("inbox-row-title")).toHaveAttribute("title", expect.stringContaining("AU-GST standard rate 10% from 1 July 2000, source AU-10"));   // the row says it short (item 202)
    expect(screen.getByText("Reason: Rate as in the Act")).toBeInTheDocument();
    expect(await screen.findByText(/Mara Maker/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Review and approve/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Continue to approve" }));
    const ask = await screen.findByRole("dialog", { name: /^Approve:/ });
    const reason = within(ask).getByLabelText(/^Reason/);
    expect(reason).toHaveValue("");                                                                  // item 328: one click puts it in, not the page
    fireEvent.click(await within(ask).findByRole("button", { name: "Use this reason" }));
    expect(reason).toHaveValue("Checked: AU-GST standard rate 10% from 1 July 2000, source AU-10.");
    type(reason, "Checked the Act, s 9-70");
    fireEvent.click(within(ask).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(svc.approveInboxItem).toHaveBeenCalledWith("staged_rate", 36, { reason: "Checked the Act, s 9-70" }));
    const notice = await screen.findByTestId("inbox-notice");
    expect(notice).toHaveTextContent(/Next: Publish/);
    expect(within(notice).getByRole("link", { name: "Go to publish" })).toHaveAttribute("href", "/super-admin/tax/rates?open=36");
  });

  it("rejects with a reason, and a refused call keeps what was typed", async () => {
    current.user = PUBLISHER;
    svc.rejectInboxItem.mockRejectedValueOnce(new Error("Someone else decided this first.")).mockResolvedValueOnce({ id: 36, status: "REJECTED" });
    show("inbox");
    fireEvent.click(await screen.findByRole("button", { name: /^Reject/ }));
    let ask = await screen.findByRole("dialog", { name: /^Reject:/ });
    fireEvent.click(within(ask).getByRole("button", { name: "Reject" }));                   // the suggested start alone is not a reason
    expect(svc.rejectInboxItem).not.toHaveBeenCalled();
    type(within(ask).getByLabelText(/^Reason/), "The start date is wrong");
    fireEvent.click(within(ask).getByRole("button", { name: "Reject" }));
    expect(await screen.findByText("Someone else decided this first.")).toBeInTheDocument();
    ask = screen.getByRole("dialog", { name: /^Reject:/ });
    expect(within(ask).getByLabelText(/^Reason/)).toHaveValue("The start date is wrong");
    fireEvent.click(within(ask).getByRole("button", { name: "Reject" }));
    expect(await screen.findByTestId("inbox-notice")).toHaveTextContent(/^Rejected:.*corrected version/);
  });

  it("offers no decision to the person who submitted it", async () => {
    svc.listApprovalsInbox.mockImplementation(() => page([inboxItem({ can_approve: false, reason_if_not: "You submitted it." })]));
    show("inbox");
    expect(await screen.findByText(/You submitted it\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(Reject|Review and approve)/ })).toBeNull();
  });
});

describe("lists, phone and keyboard (items 153, 156 and 157)", () => {
  it("finds by words, remembers the country, counts by status and keeps what needs me", async () => {
    svc.listStagedRates.mockImplementation(() => page([rate({ id: 1, status: "PENDING_REVIEW" }), rate({ id: 2, country_code: "GB", component_code: "GB-VAT", status: "ACTIVE" })]));
    show("rates");
    await screen.findByRole("button", { name: /^Open .*#1$/ });
    expect(screen.getByRole("button", { name: "Draft 1" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Needs my action/ }));
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Open .*#2$/ })).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: /^Needs my action/ }));
    type(screen.getByRole("searchbox"), "gb-vat");
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Open .*#1$/ })).toBeNull());
    type(screen.getByRole("searchbox"), "");
    type(screen.getByLabelText("Filter by country"), "AU");
    cleanup();
    show("sources");
    expect(await screen.findByLabelText("Filter by country")).toHaveValue("AU");
  });

  it.each([["sources", "listSourceRevisions", source()], ["rates", "listStagedRates", rate()], ["inbox", "listApprovalsInbox", inboxItem()]])(
    "%s turns into cards at 390px", async (path, list, row) => {
      phone();
      svc[list].mockImplementation(() => page([row]));
      const { container } = show(path);
      await waitFor(() => expect(container.querySelector("section li, section article")).toBeTruthy());
      await waitFor(() => expect(screen.queryByRole("table")).toBeNull());
      expect(await axe(container)).toHaveNoViolations();
    });

  it("a panel closes on Escape, keeps the focus inside and gives it back", async () => {
    svc.listSourceRevisions.mockImplementation(() => page([source()]));
    show("sources");
    const open = await screen.findByRole("button", { name: "Open GST Act 1999" });
    open.focus();
    fireEvent.click(open);
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true));
    fireEvent.keyDown(document.activeElement, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.activeElement).toBe(open);
  });
});
