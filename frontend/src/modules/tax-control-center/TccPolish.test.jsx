import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

// Tax Control Center polish (items 16-23), seen in production on 24 Dec 2026 after publishing the UK 20% rate.

const { svc, current } = vi.hoisted(() => ({
  current: { user: null },
  svc: Object.fromEntries([
    "listApprovalsInbox", "listApprovalsHistory", "approveInboxItem", "listSourceRevisions", "listStagedRates",
    "getStagedRateComparison", "listRateVersionsForKey", "listJurisdictions", "listComponents", "listTaxPeople",
    "getRegression", "getRetroPreview", "getReadiness", "listCoverage", "listMarketAvailability", "getProviderHealth", "listSourceMonitors",
    "listSourceReviews", "listReviewDues", "listRulePacks", "getRulePackCatalogue", "registerRulePack",
  ].map((k) => [k, vi.fn()])),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("../../service/mfaSettings", () => ({
  useMfaSettings: () => ({ tenantEnabled: false, staffRequired: false, loaded: true }), loadMfaSettings: vi.fn(), resetMfaSettings: vi.fn(),
}));
vi.mock("./taxRegistryService", async (importOriginal) => ({
  fetchAllPages: (await importOriginal()).fetchAllPages,
  ...Object.fromEntries(Object.keys(svc).map((k) => [k, (...args) => svc[k](...args)])),
}));

vi.mock("./rulePackReviewService", () => ({
  getRuleComments: () => Promise.resolve({ items: [], rules: [], commentable: false }), addRuleComment: vi.fn(),
  getPackFixtures: () => Promise.resolve({ fixtures: [], decisions: [] }), decideFixture: vi.fn(), signAllFixtures: vi.fn(),
  getRulePackChecklist: () => Promise.resolve({ code_version: "1", fixtures: { total: 0, signed: 0, rejected: 0, pending: 0 },
    regression_current: true, regression_problem: null, items: [{ key: "source:S16", label: "Source S16 approved", state: "FAILED", detail: "not in the source register" }] }),
}));

import TaxControlCenterPage from "./TaxControlCenterPage";
import { CountryCell, CountryFilter, formatShortDateTime, resetPeopleCache } from "./shared";
import { flagUrl } from "./flags";
import { activeRateText } from "./RatesScreen";
import { FACT_LABELS, MarketList, factLabel, inForceText, marketsSummary } from "./rulePackLabels";
import { TIER_LABEL } from "./SourceMonitoringScreen";

const page = (items, next = null) => Promise.resolve({ items, next_cursor: next });
const renderAt = (path) => render(
  <MemoryRouter initialEntries={[path]}>
    <Routes><Route path="/super-admin/tax/:section" element={<TaxControlCenterPage />} /></Routes>
  </MemoryRouter>,
);
const READY = { step_up_required: true, active_reviewers: 1, active_publishers: 1, publishers_with_mfa: 0, reviewers_with_mfa: 0 };

beforeEach(() => {
  current.user = { id: 2, role: "super_admin", platform_role: "tax_reviewer", first_name: "Rhea", last_name: "Reviewer", email: "rhea@tax.example" };
  Object.values(svc).forEach((fn) => fn.mockReset());
  svc.listApprovalsInbox.mockImplementation(() => page([]));
  svc.listApprovalsHistory.mockImplementation(() => page([]));
  svc.listStagedRates.mockImplementation(() => page([]));
  svc.listSourceRevisions.mockImplementation(() => page([]));
  svc.listJurisdictions.mockImplementation(() => page([]));
  svc.listComponents.mockImplementation(() => page([]));
  svc.listTaxPeople.mockImplementation(() => page([]));
  svc.listRateVersionsForKey.mockResolvedValue({ items: [] });
  svc.getRegression.mockResolvedValue({ report: null, current_problem: null });
  svc.getRetroPreview.mockResolvedValue({ retroactive: false, preview: null, current_problem: null });
  svc.listCoverage.mockImplementation(() => page([]));
  svc.listMarketAvailability.mockImplementation(() => page([]));
  svc.getProviderHealth.mockResolvedValue({ providers: [] });
  svc.listSourceMonitors.mockResolvedValue({ items: [] });
  svc.listSourceReviews.mockResolvedValue({ items: [] });
  svc.listReviewDues.mockResolvedValue({ items: [] });
  svc.listRulePacks.mockImplementation(() => page([]));
  svc.getRulePackCatalogue.mockResolvedValue({ items: [] });
  resetPeopleCache();
});
afterEach(cleanup);

// ── 18 ──────────────────────────────────────────────────────────────────
describe("country labels with bundled SVG flags (item 18)", () => {
  it("shows [flag] United Kingdom then a small GB, with no emoji", () => {
    const { container } = render(<CountryCell code="GB" />);
    const img = container.querySelector("img[data-flag='GB']");
    expect(img).not.toBeNull();
    expect(img.getAttribute("alt")).toBe("");                              // decorative: name and code are next to it
    expect(img.getAttribute("src")).toBe(flagUrl("GB"));
    expect(img.getAttribute("src")).not.toMatch(/^https?:/);              // bundled with the app, never a CDN
    expect(container.textContent).toBe("United Kingdom GB");
    expect(container.textContent).not.toMatch(/\p{Regional_Indicator}/u);
    expect(screen.getByText("GB").className).toMatch(/text-xs/);
  });

  it("uses the EU flag for EU and a neutral code badge when there is no flag", () => {
    const eu = render(<CountryCell code="EU" />);
    expect(eu.container.querySelector("img[data-flag='EU']")).not.toBeNull();
    cleanup();
    const none = render(<CountryCell code="ZZ" name="Test market" />);
    expect(none.container.querySelector("img")).toBeNull();
    expect(none.container.querySelector("[data-flag-fallback='ZZ']")).toHaveTextContent("ZZ");
  });

  it("the country filter lists 'United Kingdom (GB)', sorted by name, without emoji", () => {
    render(<CountryFilter id="c" value="" onChange={() => {}} codes={["GB", "DE"]} />);
    const options = within(screen.getByLabelText("Filter by country")).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["All countries", "Germany (DE)", "United Kingdom (GB)"]);
  });
});

// ── 16 / 17 ─────────────────────────────────────────────────────────────
describe("rates (items 16 and 17)", () => {
  const published = {
    id: 31, origin: "MANUAL", component_id: 1, component_code: "GB-VAT", component_name: "UK VAT", tax_code: "standard",
    product_scope: "GENERAL", rate_kind: "STANDARD", rate_percent: "20.000000", valid_from: "2011-01-04", valid_to: null,
    source: { id: 4, handoff_ref: "UK-01", title: "VAT: rates of VAT on goods and services — a very long official title that used to wrap over five lines" },
    status: "PUBLISHED", country_code: "GB", country_name: "United Kingdom", jurisdiction_code: "GB", published_rate_version_id: 1,
  };

  it("a published proposal says it is the active rate, with version, date and publisher", async () => {
    const pv = { id: 1, status: "ACTIVE", published_at: "2026-12-24T10:05:00Z", published_by_label: "Chen Publisher (chen@tax.example)" };
    svc.listStagedRates.mockImplementation(() => page([published]));
    svc.getStagedRateComparison.mockResolvedValue({ staged: published, component: {}, superseded: null, overlapping_active: [],
      active_for_key: [], errors: [], conflicts: [], warnings: [], published_version_id: 1, published_version: pv });
    renderAt("/super-admin/tax/rates");
    fireEvent.click(await screen.findByRole("button", { name: /^Open .*#31$/ }));
    const dialog = await screen.findByRole("dialog");
    const card = await within(dialog).findByTestId("published-card");
    expect(card).toHaveTextContent(`This is the active rate — version #1, published ${formatShortDateTime(pv.published_at)} by Chen Publisher (chen@tax.example)`);
    expect(within(dialog).queryByText(/No ACTIVE rate for this key yet/)).toBeNull();
    expect(activeRateText({ id: 2 })).toBe("This is the active rate — version #2, published");
  });

  it("wraps a long source title to two lines at most, with the full title as a tooltip", async () => {
    svc.listStagedRates.mockImplementation(() => page([published]));
    renderAt("/super-admin/tax/rates");
    const table = await screen.findByRole("table", { name: "Staged rates" });
    const full = `UK-01 · ${published.source.title}`;
    const cell = within(table).getByTitle(full);
    expect(cell.className).toMatch(/line-clamp-2.*break-words/);
    expect(cell).toHaveTextContent(full);
  });
});

// ── 19 ──────────────────────────────────────────────────────────────────
describe("approvals inbox Waiting · Decided (item 19)", () => {
  it("shows decided items with outcome, who decided, when, reason and the value", async () => {
    svc.listApprovalsHistory.mockImplementation(() => page([
      { kind: "staged_rate", id: 31, title: "GB-VAT standard/GENERAL 20% from 2011-01-04", value: "20%", outcome: "PUBLISHED",
        decided_by: 7, decided_by_label: "Chen Publisher (chen@tax.example)", decided_at: "2026-12-24T10:05:00Z",
        reason: "Publishing the checked HMRC rate", submitted_by_label: "Mara Reviewer (mara@tax.example)" },
      { kind: "staged_rate", id: 30, title: "GB-VAT reduced 5%", value: "5%", outcome: "REJECTED", decided_by: 7,
        decided_by_label: "Chen Publisher (chen@tax.example)", decided_at: "2026-12-23T09:00:00Z", reason: null },
    ]));
    renderAt("/super-admin/tax/inbox");
    const tabs = await screen.findByRole("tablist", { name: "Approvals" });
    expect(within(tabs).getAllByRole("tab").map((t) => t.textContent.replace(/ \(.*\)/, ""))).toEqual(["Waiting", "Decided"]);
    expect(within(tabs).getByRole("tab", { name: /Waiting/ })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(within(tabs).getByRole("tab", { name: "Decided" }));
    const items = await screen.findAllByTestId("decided-item");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Published");
    expect(items[0]).toHaveTextContent("20%");
    expect(items[0]).toHaveTextContent("by Chen Publisher (chen@tax.example)");
    expect(items[0]).toHaveTextContent(formatShortDateTime("2026-12-24T10:05:00Z"));
    expect(items[0]).toHaveTextContent("Reason: Publishing the checked HMRC rate");
    expect(items[1]).toHaveTextContent("Rejected");
    expect(items[1]).toHaveTextContent("No reason recorded");
    expect(svc.listApprovalsHistory).toHaveBeenCalled();
  });
});

// ── 20 ──────────────────────────────────────────────────────────────────
describe("overview MFA check (item 20)", () => {
  it("is amber with the go-live note while MFA is switched off", async () => {
    svc.getReadiness.mockResolvedValue({ ...READY, ready: false, staff_mfa_switched_off: true });
    renderAt("/super-admin/tax/overview");
    expect(await screen.findByText("MFA is switched off on this server — publishing works now, but this check must pass before go-live.")).toBeInTheDocument();
    expect(screen.getByText("Must pass before go-live")).toBeInTheDocument();
    expect(screen.queryByText("Health check failed")).toBeNull();
  });

  it("stays red when MFA is on and the check really fails", async () => {
    svc.getReadiness.mockResolvedValue({ ...READY, ready: false, staff_mfa_switched_off: false });
    renderAt("/super-admin/tax/overview");
    expect(await screen.findByText("Health check failed")).toBeInTheDocument();
    expect(screen.queryByText(/MFA is switched off on this server/)).toBeNull();
  });
});

// ── 21 ──────────────────────────────────────────────────────────────────
describe("source monitoring (item 21)", () => {
  it("labels revalidation reminders, tiers in words and dates without seconds", async () => {
    svc.listReviewDues.mockResolvedValue({ items: [
      { id: 1, label: "UK-01 VAT rates", tier: "NATIONAL_VAT_GST", next_review_due: "2026-12-31T16:27:45Z", overdue: false },
      { id: 2, label: "S11", tier: "NATIONAL_VAT_GST", next_review_due: "2026-12-31T16:27:45Z", overdue: false },
    ] });
    renderAt("/super-admin/tax/source-monitoring");
    expect(await screen.findByText(/Revalidation reminders only — no automatic change monitoring set up yet/)).toBeInTheDocument();
    expect(screen.queryByText("No source is monitored yet.")).toBeNull();
    const due = formatShortDateTime("2026-12-31T16:27:45Z");
    expect(due).toMatch(/^\d{1,2} Dec 2026, \d{2}:\d{2}$/);                 // "31 Dec 2026, 16:27": no seconds
    expect(screen.getAllByText(`(National VAT/GST; due ${due})`)).toHaveLength(2);
    expect(screen.queryByText(/National vat gst/)).toBeNull();
    expect(TIER_LABEL.HIGH_VOLATILITY).toBe("High volatility");
  });
});

// ── 22 / 23 ─────────────────────────────────────────────────────────────
describe("rule packs (items 22 and 23)", () => {
  const EU = ["AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT",
    "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"].map((c) => ({ jurisdiction_code: c, tax_type: "VAT" }));

  it("reads facts, dates and long market lists in words", () => {
    expect(factLabel("ADDRESS_AMBIGUOUS")).toBe("Address is ambiguous");
    expect(factLabel("SOMETHING_NEW")).toBe("Something new");
    expect(Object.keys(FACT_LABELS)).toHaveLength(16);
    expect(inForceText({ valid_from: null, valid_to: null })).toBe("Always · open-ended");
    expect(inForceText({ valid_from: "2026-01-01", valid_to: "2027-01-01" })).toBe("From 1 Jan 2026 · until 1 Jan 2027 (not included)");
    expect(inForceText({ valid_from: "2011-01-04", valid_to: null })).toBe("From 4 Jan 2011 · open-ended");
    expect(marketsSummary(EU)).toBe("27 EU markets");
    expect(marketsSummary([{ jurisdiction_code: "GB", tax_type: "VAT" }])).toBe("GB VAT");
    render(<MarketList markets={EU} />);
    expect(screen.getByText("27 EU markets")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show all" }));
    expect(screen.getByText(/AT VAT, BE VAT/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show less" })).toHaveAttribute("aria-expanded", "true");
  });

  it("says which coded pack a version runs and flags newer code without registering anything", async () => {
    const hash = "a".repeat(64);
    const pack = { id: 1, code: "GB-VAT-DOMESTIC-SERVICES", version: "1", status: "ACTIVE", integrity: "MATCH", code_hash: hash,
      running_code_hash: hash, markets: [{ jurisdiction_code: "GB", tax_type: "VAT" }], required_facts: ["ADDRESS_AMBIGUOUS", "TAX_DATE_MISSING"],
      rounding_rule: "PER_LINE", rounding_mode: "HALF_UP", valid_from: null, valid_to: null, source_dependencies: [],
      runs: { class_name: "UkVatDomesticServices", code_version: "1", running_code_hash: hash }, newer_code_versions: ["2", "3"] };
    svc.listRulePacks.mockImplementation(() => page([pack]));
    svc.getRulePackCatalogue.mockResolvedValue({ items: [{ code: pack.code, version: "1", markets: pack.markets, source_dependencies: [],
      rounding_rule: "PER_LINE", rounding_mode: "HALF_UP", versions: [
        { version: "1", class_name: "UkVatDomesticServices", code_hash: hash, catalogue_default: true, registered: true },
        { version: "3", class_name: "UkVatDomesticServicesV3", code_hash: "b".repeat(64), catalogue_default: false, registered: false },
      ] }] });
    renderAt("/super-admin/tax/rule-packs");
    const table = await screen.findByRole("table", { name: "Rule-pack registry versions" });
    expect(within(table).getByText("UkVatDomesticServices · v1")).toBeInTheDocument();
    expect(within(table).getByText("Newer code: v3")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: /^United Kingdom.*1 version not registered/ }));
    expect(screen.getByRole("list", { name: `Coded versions of ${pack.code}` })).toHaveTextContent("Not registered");
    fireEvent.click(within(table).getByRole("button", { name: /^Open .*#1$/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Newer code available: v3 — register a draft (also in code: v2)")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Show all required facts" }));
    expect(within(dialog).getByText("Address is ambiguous")).toBeInTheDocument();
    expect(within(dialog).getByText("ADDRESS_AMBIGUOUS")).toBeInTheDocument();
    expect(within(dialog).getByText("Always · open-ended")).toBeInTheDocument();
    expect(svc.registerRulePack).not.toHaveBeenCalled();
  });
});
