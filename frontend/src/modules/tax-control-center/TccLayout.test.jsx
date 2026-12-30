import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { axe } from "../../test/a11y";

// Items 186 to 202 (29 Dec 2026). What the readiness rows say comes from the backend: tests/privacy/test_tcc_readiness_186_192.py.
vi.setConfig({ testTimeout: 20000 });

const { svc, review, pilot, mfa, current } = vi.hoisted(() => {
  const empty = () => Promise.resolve({ items: [], next_cursor: null });
  const lazy = (make) => new Proxy({}, { get: (o, k) => (o[k] ||= vi.fn(make)) });
  return { current: { user: null }, svc: lazy(empty), review: lazy(() => Promise.resolve({})), pilot: lazy(empty),
           mfa: { tenantEnabled: false, staffRequired: false, loaded: true } };
});
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("../../service/mfaSettings", () => ({ useMfaSettings: () => mfa, loadMfaSettings: vi.fn(), resetMfaSettings: vi.fn() }));
vi.mock("./taxRegistryService", async (importOriginal) => {
  const real = await importOriginal();
  return { ...Object.fromEntries(Object.keys(real).map((k) => [k, (...a) => svc[k](...a)])), fetchAllPages: real.fetchAllPages };
});
vi.mock("./rulePackReviewService", async (importOriginal) =>
  Object.fromEntries(Object.keys(await importOriginal()).map((k) => [k, (...a) => review[k](...a)])));
vi.mock("./pilotService", async (importOriginal) =>
  Object.fromEntries(Object.keys(await importOriginal()).map((k) => [k, (...a) => pilot[k](...a)])));

import MfaOffBanner from "../../components/MfaOffBanner";
import { clearStoredSession, setStoredSession } from "../../service/sessionStorage";
import PilotReadinessPage from "./PilotReadinessPage";
import TaxControlCenterPage from "./TaxControlCenterPage";
import { GATES, listClassLabel, listModeLabel } from "./gates";
import { humanize, resetPeopleCache } from "./shared";

const page = (items) => Promise.resolve({ items, next_cursor: null });
const show = (path) => render(
  <MemoryRouter initialEntries={[`/super-admin/tax/${path}`]}>
    <Routes><Route path="/super-admin/tax/:section" element={<TaxControlCenterPage />} /></Routes>
  </MemoryRouter>,
);
const readiness = () => render(<MemoryRouter><PilotReadinessPage /></MemoryRouter>);
const REVIEWER = { id: 9, role: "super_admin", platform_role: "tax_reviewer" };
const PUBLISHER = { id: 7, role: "super_admin", platform_role: "tax_publisher" };
const AUDITOR = { id: 3, role: "super_admin", platform_role: "auditor" };
const market = (over = {}) => ({ id: 7, jurisdiction_id: 3, tax_type_id: 4, jurisdiction_code: "AU", tax_type: "GST", transaction_class: "B2B_DIGITAL",
  mode: "NATIVE_RULEPACK_APPROVED", status: "IN_APPROVAL", gates: {}, created_by_user_id: 9, maker_user_id: 9, created_at: "2026-12-20T09:00:00Z", ...over });

beforeEach(() => {
  vi.clearAllMocks();
  Object.assign(mfa, { tenantEnabled: false, staffRequired: false });
  svc.listTaxPeople.mockImplementation(() => page([
    { id: 9, name: "Mara Maker", email: "mara@example.com", platform_roles: ["TAX_REVIEWER"], active: true },
    { id: 7, name: "Chen Checker", email: "chen@example.com", platform_roles: ["TAX_PUBLISHER"], active: true }]));
  svc.getTenantDeciders.mockResolvedValue({ people: [], you_can: true, not_you: null, without_you: ["A"] });
});
afterEach(() => { cleanup(); resetPeopleCache(); localStorage.clear(); sessionStorage.clear(); });

// ── Pilot readiness ─────────────────────────────────────────────────────

const row = (key, group, done, over = {}) => ({ key, label: `Item ${key}`, group, done, owner: "Tax Publisher", detail: `About ${key}.`, link: `/super-admin/tax/${key}`,
  link_label: `Open ${key}`, next: done ? null : `Do ${key}.`, evidence: [], ...over });
const step = (key, over = {}) => ({ key, label: `Step ${key}`, next: `Try ${key}.`, done: false, how: null, detail: null, by: null, at: null, ...over });
const TEST = { notice: "For information. It is not needed to activate a country.", rows: [
  step("company", { done: true, how: "records", detail: "1 company has its tax registration." }), step("invoice"),
  step("refusals", { done: true, how: "person", by: "Mara Maker (mara@example.com)", at: "2026-12-29T09:00:00+00:00", detail: "Goods refused" })] };
const launch = (over = {}) => ({ country: "AU", name: "Australia", notice: "Approves nothing.", pilots: [],
  groups: [{ key: "country", label: "Country tax setup" }, { key: "go_live", label: "Go-live steps (all countries)" }],
  rows: [
    row("sources", "country", true), row("rates", "country", true),
    row("rule-packs", "country", true, { evidence: [
      { text: "Rule pack #3: published", by: "Chen Checker (chen@example.com)", at: "2026-12-28T10:00:00+00:00", link: "/super-admin/tax/rule-packs?open=3" },
      { text: "Evidence export of rule pack #3: not made yet", by: null, at: null, link: "/super-admin/tax/rule-packs?open=3&section=evidence" }] }),
    row("mfa", "go_live", false, { owner: "Operations", detail: "Not switched on yet for Zoiko staff. Operations turns it on before go-live.", link: "/super-admin/governance/configuration", link_label: "Open Configuration" }),
    row("pilots", "go_live", false, { detail: "No pilot company named for Australia yet.", link: "/super-admin/tax-certification", link_label: "Open the certification register" }),
  ], tenant_test: TEST, ...over });
const NO_SCOPE = { no_scope: "No AU scope is registered yet.", no_scope_help: { what: "A scope is one company's combination.", why: "No pilot company is named.", next: "A Release Signatory registers it.",
  link: "/super-admin/tax-certification", link_label: "Open the certification register" } };

describe("Pilot readiness (items 186 to 190, 192, 197, 198)", () => {
  beforeEach(() => {
    current.user = PUBLISHER;
    pilot.getReadiness.mockResolvedValue({ items: [], launch: launch(), ...NO_SCOPE });
  });

  it("186: counts the country's own work apart from the shared steps", async () => {
    const { container } = readiness();
    const own = await screen.findByTestId("launch-country");
    expect(within(own).getByRole("heading")).toHaveTextContent("Country tax setup: 3 of 3 ✓");
    const shared = screen.getByTestId("launch-go_live");
    expect(within(shared).getByRole("heading")).toHaveTextContent(/^Go-live steps \(all countries\): 0 of 2$/);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("187, 188: an open row has a sentence, its owner, the next step and a link", async () => {
    readiness();
    const pilots = (await screen.findByText("Item pilots")).closest("tr");
    expect(pilots).toHaveTextContent("No pilot company named for Australia yet.");
    expect(pilots).toHaveTextContent("Tax Publisher");
    expect(within(pilots).getByTestId("next-step")).toHaveTextContent("Next: Do pilots.");
    expect(within(pilots).getByRole("link", { name: "Open the certification register" })).toHaveAttribute("href", "/super-admin/tax-certification");
    expect(within(screen.getByText("Item sources").closest("tr")).queryByTestId("next-step")).toBeNull();
  });

  it("189: says what a scope is, why there is none, and where to add one", async () => {
    readiness();
    const box = await screen.findByTestId("no-scope");
    for (const t of ["No AU scope is registered yet.", NO_SCOPE.no_scope_help.what, NO_SCOPE.no_scope_help.why]) expect(box).toHaveTextContent(t);
    expect(within(box).getByRole("link")).toHaveAttribute("href", "/super-admin/tax-certification");
  });

  it("190: a done row shows who did it and when, with a link to the record", async () => {
    readiness();
    const pack = (await screen.findByText("Item rule-packs")).closest("tr");
    expect(within(pack).getByRole("link", { name: "Rule pack #3: published" })).toHaveAttribute("href", "/super-admin/tax/rule-packs?open=3");
    expect(pack).toHaveTextContent(/Chen Checker \(chen@example\.com\), 28 Dec 2026/);
    expect(pack).toHaveTextContent("Evidence export of rule pack #3: not made yet");
  });

  it("197: chips for the status, item names that are no links, and no link to a screen this person can't open", async () => {
    readiness();
    const pack = (await screen.findByText("Item rule-packs")).closest("tr");
    expect(within(pack).getByText("Done").closest(".rounded-full").className).toContain("emerald");
    expect(within(screen.getByText("Item mfa").closest("tr")).getByText("Not done").closest(".rounded-full").className).toContain("amber");
    expect(screen.queryByRole("link", { name: /^Item/ })).toBeNull();
    expect(screen.getByText("Item mfa").closest("tr")).toHaveTextContent("Open Configuration (your role can't open this screen)");
    cleanup();
    current.user = AUDITOR;
    readiness();
    await screen.findByText("Rule pack #3: published");
    expect(screen.queryByRole("link", { name: "Rule pack #3: published" })).toBeNull();
    expect(screen.getAllByRole("link", { name: "Open the certification register" }).length).toBeGreaterThan(0);
  });

  it("198: country tabs with a flag, kept after a reload", async () => {
    readiness();
    const au = await screen.findByRole("button", { name: "Australia" });
    expect(screen.getByRole("button", { name: "United Kingdom" })).toHaveAttribute("aria-pressed", "true");
    expect(au.querySelector("[data-flag='AU']")).toBeTruthy();
    fireEvent.click(au);
    await waitFor(() => expect(pilot.getReadiness).toHaveBeenLastCalledWith("AU"));
    cleanup();
    readiness();
    expect(await screen.findByRole("button", { name: "Australia" })).toHaveAttribute("aria-pressed", "true");
    expect(pilot.getReadiness).toHaveBeenLastCalledWith("AU");
  });

  it("192: ticks from records can't be changed; a person ticks and unticks the rest", async () => {
    pilot.tickTenantTest.mockResolvedValue({ ...TEST, rows: [TEST.rows[0], step("invoice", { done: true, how: "person", by: "Chen Checker", at: "2026-12-29T10:00:00+00:00", detail: "INV tried" }), TEST.rows[2]] });
    readiness();
    const box = await screen.findByTestId("tenant-test");
    expect(within(box).getByRole("heading")).toHaveTextContent("Tenant test: 2 of 3");
    expect(box).toHaveTextContent("not needed to activate a country");
    expect(within(box).getByText("Step company").closest("tr")).toHaveTextContent("The company's records");
    expect(within(box).queryByRole("button", { name: /Step company/ })).toBeNull();
    expect(within(box).getByText("Step refusals").closest("tr")).toHaveTextContent(/Mara Maker \(mara@example\.com\), 29 Dec 2026/);
    fireEvent.click(within(box).getByRole("button", { name: /^Mark as tested *: Step invoice$/ }));
    fireEvent.change(within(box).getByLabelText(/^What was tested/), { target: { value: "INV tried" } });
    fireEvent.click(within(box).getByRole("button", { name: "Save tick" }));
    await waitFor(() => expect(pilot.tickTenantTest).toHaveBeenCalledWith("UK", "invoice", true, "INV tried"));
    expect(await within(box).findByText("INV tried")).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: /^Remove tick *: Step refusals$/ }));
    await waitFor(() => expect(pilot.tickTenantTest).toHaveBeenLastCalledWith("UK", "refusals", false, undefined));
  });

  it("192: an auditor only reads", async () => {
    current.user = AUDITOR;
    readiness();
    expect(within(await screen.findByTestId("tenant-test")).queryByRole("button")).toBeNull();
  });
});

// ── Overview ────────────────────────────────────────────────────────────

describe("Overview (items 191 and 199)", () => {
  const AU = ["B2B_SERVICES", "B2C_SERVICES", "B2B_DIGITAL", "B2C_DIGITAL"];
  beforeEach(() => {
    current.user = REVIEWER;
    svc.getReadiness.mockResolvedValue({ ready: false, staff_mfa_switched_off: true, active_reviewers: 1, active_publishers: 2, publishers_with_mfa: 0 });
    svc.getProviderHealth.mockResolvedValue({ providers: [] });
    svc.listCoverage.mockImplementation(() => page([...AU.map((c) => ({ jurisdiction_code: "AU", tax_type: "GST", transaction_class: c, state: "SUPPORTED" })),
      { jurisdiction_code: "GB", tax_type: "VAT", transaction_class: "B2B_DIGITAL", state: "SUPPORTED" }]));
    svc.listMarketAvailability.mockImplementation(() => page([
      ...[5, 8, 9, 10].map((id, i) => market({ id, status: "ACTIVE", transaction_class: AU[i] })), market({ id: 6, status: "REJECTED" }), market({ id: 4, status: "SUPERSEDED" }),
      market({ id: 3, status: "ACTIVE", jurisdiction_code: "GB", tax_type: "VAT" })]));
  });

  it("191: counts active markets by country and links each sale type to its market", async () => {
    show("overview");
    const au = await screen.findByTestId("coverage-AU");
    expect(au).toHaveTextContent("Australia: 4");
    expect(within(au).getAllByRole("link").map((l) => l.getAttribute("href").split("=")[1])).toEqual(["5", "8", "9", "10"]);
    expect(within(au).getByRole("link", { name: "Digital · B2B #9" })).toHaveAttribute("href", "/super-admin/tax/availability?open=9");
    expect(screen.getByTestId("coverage-GB")).toHaveTextContent("United Kingdom: 1");
    expect(screen.getByText(/^Supported: 5 · Limited: 0/)).toBeInTheDocument();
  });

  it("199: four cards, the badge on its own line, each with a link to its screen", async () => {
    const { container } = show("overview");
    const cards = await screen.findAllByTestId("overview-card");
    expect(cards.map((c) => c.getAttribute("aria-label"))).toEqual(["Two-person publishing", "Waiting for approval", "Published coverage", "Providers"]);
    expect(within(cards[0]).getByTestId("card-badge")).toHaveTextContent(/^Must pass before go-live$/);
    expect(cards.map((c) => [...c.querySelectorAll("a")].at(-1).getAttribute("href"))).toEqual(
      ["/super-admin/tax/rates", "/super-admin/tax/inbox", "/super-admin/tax/availability", "/super-admin/tax/providers"]);
    expect(await axe(container)).toHaveNoViolations();
  });
});

// ── Tabs, market details, lists ─────────────────────────────────────────

describe("the tab bar (item 193)", () => {
  it("has arrows instead of a scrollbar when tabs are hidden, and none when all fit", async () => {
    current.user = REVIEWER;
    const width = (k, v) => vi.spyOn(HTMLElement.prototype, k, "get").mockReturnValue(v);
    show("inbox");
    await screen.findByRole("heading", { name: "Approvals inbox" });
    expect(screen.queryByRole("button", { name: "Show more tabs" })).toBeNull();
    cleanup();
    const spies = [width("clientWidth", 500), width("scrollWidth", 2000)];
    show("inbox");
    const more = await screen.findByRole("button", { name: "Show more tabs" });
    expect(more).toBeEnabled();
    expect(screen.getByRole("button", { name: "Show earlier tabs" })).toBeDisabled();
    const scroller = screen.getByRole("navigation", { name: "Tax Control Center sections" }).parentElement;
    expect(scroller.className).toContain("scrollbar-width:none");
    scroller.scrollTo = undefined;
    fireEvent.click(more);
    expect(scroller.scrollLeft).toBeGreaterThan(0);
    spies.forEach((s) => s.mockRestore());
  });
});

describe("market details (items 194 and 195)", () => {
  const SHA = "0123456789abcdef".repeat(3) + "fedcba9876543210";
  const open = async (over, user = PUBLISHER) => {
    current.user = user;
    svc.listMarketAvailability.mockImplementation(() => page([market(over)]));
    show("availability?open=7");
    return screen.findByRole("dialog");
  };

  it("194: evidence and notes on their own lines, long hashes short with a copy button", async () => {
    const writeText = vi.fn().mockResolvedValue();
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const dialog = await open({ gates: { [GATES[0].key]: { status: "PASSED", evidence_ref: `AU-10 (rev 20), sha256 ${SHA}`, notes: "Read in full" } } });
    const [evidence, notes] = [within(dialog).getByText("Evidence:", { selector: "li:first-child span" }).parentElement, within(dialog).getByText("Notes:", { selector: "li span" }).parentElement];
    expect(evidence).not.toBe(notes);
    expect(evidence).toHaveTextContent("Evidence: AU-10 (rev 20), sha256 01234567…76543210");
    expect(notes).toHaveTextContent("Notes: Read in full");
    expect(within(dialog).queryByText(SHA)).toBeNull();
    fireEvent.click(within(evidence).getByRole("button", { name: "Copy the hash in evidence" }));
    expect(writeText).toHaveBeenCalledWith(SHA);
  });

  it("195: one main button, Reject in red and the rest secondary, in the footer", async () => {
    const dialog = await open({});
    const footer = within(dialog).getByTestId("availability-footer");
    const buttons = within(footer).getAllByRole("button").filter((b) => ["Approve", "Reject"].includes(b.textContent));
    expect(buttons.map((b) => b.textContent)).toEqual(["Reject", "Approve"]);
    expect(buttons[0].className).toContain("text-red-700");
    expect(footer.querySelectorAll("[data-main]")).toHaveLength(1);
    cleanup();
    const draft = await open({ status: "VALIDATED" }, REVIEWER);
    const names = [...within(draft).getByTestId("availability-footer").querySelectorAll("button")].map((b) => b.textContent);
    expect(names.indexOf("Submit for approval")).toBeGreaterThan(names.indexOf("Amend"));
    expect(within(draft).getByTestId("availability-footer").querySelectorAll("[data-main]")).toHaveLength(1);
  });

  it("196: short labels in the list with the full name on hover, and one spelling of rule pack", async () => {
    current.user = REVIEWER;
    svc.listMarketAvailability.mockImplementation(() => page([market()]));
    show("availability");
    const table = await screen.findByRole("table");
    expect(within(table).getByText("Digital · B2B")).toHaveAttribute("title", "Digital services (such as software or SaaS) to businesses (B2B_DIGITAL)");
    expect(within(table).getByText("Native rule pack")).toHaveAttribute("title", "Native rule pack approved");
    expect(table).not.toHaveTextContent(/B2B_DIGITAL|rulepack/i);
    expect([listClassLabel("B2C_GOODS"), listModeLabel("UNSUPPORTED"), humanize("NATIVE_RULEPACK_APPROVED")]).toEqual(["Goods · B2C", null, "Native rule pack approved"]);
  });
});

describe("approvals inbox rows (item 202)", () => {
  it("shows the item, the name and the time, a short reason, and the buttons on the right", async () => {
    current.user = PUBLISHER;
    const reason = `Gates checked. ${"More words about the gates. ".repeat(8)}`.trim();
    svc.listApprovalsInbox.mockImplementation(() => page([{ kind: "market_availability", id: 7, title: "x", country_code: "AU", submitted_by: 9, submitted_at: "2026-12-29T08:00:00Z",
      can_approve: true, reason, summary: "Market availability #7 · AU GST · Digital services to businesses", sentence: "Australia GST, digital services: set to \"Native rule pack approved\"" }]));
    show("inbox");
    expect(await screen.findByTestId("inbox-row-title")).toHaveTextContent(/^#7 · AU GST · Digital services to businesses$/);
    const asked = await screen.findByText(/^Mara Maker, 29 Dec 2026/);
    expect(asked).toHaveAttribute("title", "Mara Maker (mara@example.com)");
    const line = screen.getByTestId("inbox-row-reason");
    expect(line.textContent.length).toBeLessThan(105);
    expect(line.textContent).toMatch(/…$/);
    expect(line).toHaveAttribute("title", reason);
    expect(screen.getByRole("button", { name: /^Review and approve/ }).closest("td").className).toContain("text-right");
  });
});

// ── The server warning ──────────────────────────────────────────────────

describe("the MFA warning (item 200)", () => {
  const TCC = "/super-admin/tax/rates";
  const banner = (path) => { cleanup(); render(<MfaOffBanner role="super_admin" path={path} />); return screen.queryByTestId("mfa-off-banner"); };

  it("collapses for the session on the Tax Control Center, and comes back at the next sign-in", () => {
    expect(banner(TCC)).toHaveTextContent("MFA is turned off on this server.");
    fireEvent.click(screen.getByRole("button", { name: "Hide this warning until the next sign-in" }));
    expect(screen.queryByTestId("mfa-off-banner")).toBeNull();
    expect(banner("/super-admin/tax/sources")).toBeNull();
    setStoredSession({ accessToken: "new" });                                  // a token refresh is no sign-in
    expect(banner(TCC)).toBeNull();
    setStoredSession({ accessToken: "a", user: { id: 1 }, persist: true });
    expect(banner(TCC)).not.toBeNull();
    fireEvent.click(screen.getByRole("button"));
    clearStoredSession();
    expect(banner(TCC)).not.toBeNull();
  });

  it("always stays on the Overview, Pilot readiness and the pages outside the Tax Control Center", () => {
    banner(TCC);
    fireEvent.click(screen.getByRole("button"));
    for (const path of ["/super-admin/tax/overview", "/super-admin/pilot-readiness", "/super-admin/tax-certification", "/super-admin/dashboard"]) {
      expect(banner(path)).not.toBeNull();
      expect(screen.queryByRole("button")).toBeNull();
    }
  });
});
