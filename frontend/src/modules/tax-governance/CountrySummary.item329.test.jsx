import { readFileSync } from "node:fs";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Items 329 and 329a: the country summary, "Do next", the live look every 20 seconds, and the flags with their colours.

const m = vi.hoisted(() => ({ countries: vi.fn(), detail: vi.fn(), bulk: vi.fn(), bell: null }));
vi.mock("./governanceService", async (o) => ({ ...(await o()), listSetupCountries: (...a) => m.countries(...a), getCountrySetup: (...a) => m.detail(...a),
  listSetupTaxCodes: vi.fn().mockResolvedValue({ items: [] }) }));
vi.mock("./smartHelpService", async (o) => ({ ...(await o()), getKnownTowns: () => Promise.resolve([]) }));
vi.mock("./MigrationPanel", () => ({ default: () => null }));
vi.mock("../../service/billingService", async (o) => ({ ...(await o()), productApi: { bulkTaxInclusive: (...a) => m.bulk(...a) } }));
vi.mock("../../service/notificationsLive", async (o) => ({ ...(await o()), onNewNotifications: (f) => { m.bell = f; return () => { m.bell = null; }; } }));

import CountryFlag, { hasFlag } from "../../components/CountryFlag";
import { COUNTRY_THEMES, TINT_PERCENT, flagBand } from "../../utils/countryTheme";
import { CountrySetupScreen } from "./CountrySetupScreen";

const KEYS = [["country", "Country"], ["company", "Company"], ["registration", "Tax number"], ["sale_types", "What you sell"], ["products", "Product tax codes"],
  ["customers", "Customer addresses"], ["review", "Move to automatic tax"]];
const DONE = KEYS.map(([key, label], i) => ({ n: i + 1, key, label, state: "done", need: null, button: null, waits_for: null, since: null, by: "Priya Shah", at: "2026-12-28T12:00:00+00:00" }));
const none = { total: 0, missing: 0, items: [], others: { total: 0, missing: 0, items: [] } };
const page = (over = {}, summary = {}) => ({
  country: "GB", name: "United Kingdom", status: "ready", missing: [], left: [], known_towns: [],
  config: { name: "United Kingdom", in_name: "the United Kingdom", tax_label: "VAT", currency: "GBP", number_label: "VAT registration number", checker: "HMRC", sale_types: [] },
  companies: [{ id: 7, name: "Albion UK Ltd", country_code: "GB", entity_code: "UK1" }],
  company: { id: 7, name: "Albion UK Ltd", country_code: "GB", tax_regime: "GOVERNED", missing_fields: [] },
  steps: { company: { done: true }, registration: { done: true, record: { registration_id: 3, number: "•••••6789", state: "recorded", valid_from: "2026-01-01" } },
    sale_types: { done: true, items: [] }, products: { done: true, ...none }, customers: { done: true, ...none }, review: { done: true, governed: true, migration_enabled: true, migration: null } },
  summary: { complete: true, automatic: true, since: "2026-12-30", company: { code: "UK1", legal_name: "Albion UK Ltd" }, waiting: false,
    registration: { id: 3, number: "•••••6789", country_code: "GB", valid_from: "2026-01-01", check: { state: "checked", place: "HMRC", on: "2026-12-29", result: "valid" } },
    tiles: { sale_types: 4, products: { approved: 3, total: 3 }, customers: 5, invoices: 2 }, do_next: [], timeline: DONE, ...summary }, ...over });
const COUNTRIES = { items: [{ country: "GB", name: "United Kingdom", status: "ready", missing: [], progress: { seller_entity_id: 7, company: "Albion UK Ltd", done: 7, total: 7, finished: true } },
  { country: "AU", name: "Australia", status: "ready", missing: [] }, { country: "IN", name: "India", status: "not_available", missing: [] }],
  resume: { country: "GB", seller_entity_id: 7 }, others: [{ country: "AU", name: "Australia", status: "ready", customers: 2, reason: "You have 2 customers in Australia." }] };
const show = (role = "org_admin") => render(<MemoryRouter><CountrySetupScreen user={{ role }} /></MemoryRouter>);

beforeEach(() => { vi.clearAllMocks(); m.countries.mockResolvedValue(COUNTRIES); m.detail.mockResolvedValue(page()); m.bulk.mockResolvedValue({}); });
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe("Country summary (item 329)", () => {
  it("replaces the list: header, masked number with its check, four tiles, folded steps with who and when", async () => {
    show();
    const box = await screen.findByTestId("country-summary");
    expect(within(box).getByRole("heading", { name: /United Kingdom · Automatic VAT on since 30 Dec 2026/ })).toBeInTheDocument();
    expect(box).toHaveTextContent("UK1 · Albion UK Ltd");
    expect(box).toHaveTextContent("•••••6789 · checked at HMRC 29 Dec 2026");
    expect(within(box).getByText("Products with approved codes").nextSibling).toHaveTextContent("3 of 3");
    expect(screen.queryByTestId("setup-progress")).toBeNull();
    expect(screen.queryByTestId("whats-left")).toBeNull();
    for (let n = 1; n <= 7; n += 1) expect(within(screen.getByTestId(`setup-step-${n}`)).getAllByRole("button")[0]).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByTestId("step-line-5")).toHaveTextContent("Done · Priya Shah · 28 Dec 2026");
    fireEvent.click(within(screen.getByTestId("setup-step-2")).getAllByRole("button")[0]);
    expect(within(screen.getByTestId("setup-step-2")).getAllByRole("button")[0]).toHaveAttribute("aria-expanded", "true");
  });

  it("the items come and go with the data, and each opens the right place", async () => {
    m.detail.mockResolvedValue(page({}, { do_next: [
      { key: "first_customer", label: "No customer yet", button: "Add your first customer" }, { key: "inclusive", label: "3 products add tax on top", button: "Fix 3 products", product_ids: [1, 2, 3] },
      { key: "number_check", label: "No check", button: "Record the HMRC check" }, { key: "certificate", label: "No certificate", button: "Upload the VAT certificate" },
      { key: "logo", label: "No logo", button: "Upload your logo" }] }));
    show();
    const next = await screen.findByTestId("do-next");
    expect(within(next).getByRole("link", { name: /Add your first customer/ })).toHaveAttribute("href", "/billing/customers?new=1&country=GB&currency=GBP&company=7");
    expect(within(next).getByRole("link", { name: /Upload your logo/ })).toHaveAttribute("href", "/billing/invoices/settings");
    fireEvent.click(within(next).getByRole("button", { name: "Record the HMRC check" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Record a check of •••••6789");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
    fireEvent.click(within(next).getByRole("button", { name: "Fix 3 products" }));
    m.detail.mockResolvedValue(page({}, { do_next: [{ key: "first_invoice", label: "Everything is ready", button: "Create your first invoice" }] }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Set for 3 products" }));
    await waitFor(() => expect(m.bulk).toHaveBeenCalledWith([1, 2, 3], true));
    expect(await screen.findByRole("link", { name: /Create your first invoice/ })).toHaveAttribute("href", "/billing/invoices/create?company=7");
    expect(screen.queryByTestId("next-inclusive")).toBeNull();
  });

  it("somebody who can't change the setup reads the list without buttons", async () => {
    m.detail.mockResolvedValue(page({}, { do_next: [{ key: "certificate", label: "No certificate", button: "Upload the VAT certificate" }] }));
    show("finance_approver");
    const next = await screen.findByTestId("do-next");
    expect(next).toHaveTextContent("No certificate");
    expect(within(next).queryByRole("button")).toBeNull();
  });

  it("other countries come with a reason, never one that is not available, and one click starts it", async () => {
    show();
    const box = await screen.findByTestId("other-countries");
    expect(within(box).getAllByRole("button")).toHaveLength(1);
    expect(box).toHaveTextContent("You have 2 customers in Australia.");
    expect(box).not.toHaveTextContent("India");
    fireEvent.click(within(box).getByRole("button", { name: /Australia/ }));
    await waitFor(() => expect(m.detail).toHaveBeenLastCalledWith("AU", undefined));
  });
});

describe("While setup is in progress (item 329)", () => {
  const step = (state, more = {}) => DONE.map((t) => (t.n === 4 ? { ...t, state, by: null, at: null, ...more } : t.n > 4 ? { ...t, state: "todo", need: `Need ${t.n}`, button: `Do ${t.n}`, by: null, at: null } : t));
  const inProgress = (state, more, left) => {
    const p = page({ left }, { automatic: false, complete: false, timeline: step(state, more) });
    return { ...p, steps: { ...p.steps, sale_types: { done: state === "done", items: [{ key: "B2B", label: "Services", state: state === "done" ? "approved" : "waiting" }] },
      products: { ...p.steps.products, done: false }, customers: { ...p.steps.customers, done: false }, review: { ...p.steps.review, done: false, governed: false } } };
  };
  const waiting = inProgress("waiting", { waits_for: "Fay Finance (Finance Approver)", since: "2026-12-30T09:30:00+00:00" },
    [{ key: "sale_types", step: 4, label: "1 sale type is approved", button: "See the sale types", waits_for: "Fay Finance (Finance Approver)" }]);

  it("a waiting step shows who and since when, no button; a later step shows its need and its button", async () => {
    m.detail.mockResolvedValue(waiting);
    show();
    const four = await screen.findByTestId("step-line-4");
    expect(four).toHaveTextContent(/^Waiting for Fay Finance \(Finance Approver\) · since 30 Dec 2026 \d\d:\d\d$/);
    expect(screen.queryByRole("button", { name: "See the sale types" })).toBeNull();
    expect(screen.getByTestId("step-line-6")).toHaveTextContent("Need 6");
    fireEvent.click(screen.getByRole("button", { name: "Do 6" }));
    expect(within(screen.getByTestId("setup-step-6")).getAllByRole("button")[0]).toHaveAttribute("aria-expanded", "true");
  });

  it("turns green without a reload within 20 seconds, says so, and then stops asking", async () => {
    m.detail.mockResolvedValue(waiting);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    show();
    await screen.findByTestId("step-line-4");
    const calls = m.detail.mock.calls.length;
    m.detail.mockResolvedValue(inProgress("done", { by: "Zoiko", at: "2026-12-30T10:00:00+00:00" }, []));
    await act(async () => { await vi.advanceTimersByTimeAsync(19000); });
    expect(m.detail.mock.calls.length).toBe(calls);
    await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
    expect(within(screen.getByTestId("setup-step-4")).getByText("Done")).toBeInTheDocument();
    expect(screen.getByTestId("setup-news")).toHaveTextContent("What you sell: done.");
    const after = m.detail.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(60000); });
    expect(m.detail.mock.calls.length).toBe(after);
  });

  it("looks at once when a notification arrives", async () => {
    m.detail.mockResolvedValue(waiting);
    show();
    await screen.findByTestId("step-line-4");
    await waitFor(() => expect(m.bell).toBeTruthy());
    m.detail.mockResolvedValue(inProgress("done", { by: "Zoiko" }, []));
    await act(async () => { await m.bell([]); });
    expect(within(screen.getByTestId("setup-step-4")).getByText("Done")).toBeInTheDocument();
  });
});

describe("Flags and colours (item 329a)", () => {
  const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const lum = (c) => { const [r, g, b] = c.map((v) => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const mix = (over, under, p) => over.map((v, i) => (v * p + under[i] * (100 - p)) / 100);

  it("every country the setup lists has a flag, a theme, and alt text", () => {
    const source = readFileSync("../backend/app/modules/tax/country_setup.py", "utf8");
    const listed = [...source.split("COUNTRIES: Dict")[1].split("LISTED_ONLY")[0].matchAll(/^ {4}"([A-Z]{2})": \{/gm), ...source.match(/^LISTED_ONLY = .*$/m)[0].matchAll(/"([A-Z]{2})":/g)].map((x) => x[1]);
    expect(listed).toEqual(expect.arrayContaining(["GB", "AU", "IN"]));
    for (const code of listed) { expect(hasFlag(code)).toBe(true); expect(COUNTRY_THEMES[code]).toBeTruthy(); }
    render(<CountryFlag code="GB" name="United Kingdom" />);
    expect(screen.getByRole("img", { name: "United Kingdom flag" })).toBeInTheDocument();
    expect(COUNTRY_THEMES.IN.colours).toEqual(["#FF9933", "#FFFFFF", "#138808", "#000080"]);
    expect(flagBand("AU")).toContain("#012169, #FFFFFF, #E4002B");
  });

  it("chip text keeps 4.5:1 on the tint of every flag, in light and dark", () => {
    expect(TINT_PERCENT).toBeGreaterThanOrEqual(5);
    expect(TINT_PERCENT).toBeLessThanOrEqual(8);
    for (const { main } of Object.values(COUNTRY_THEMES)) {
      const light = mix(rgb(main), [255, 255, 255], TINT_PERCENT);
      const dark = mix(rgb(main), rgb("#0f172a"), TINT_PERCENT);
      for (const text of ["#0f172a", "#334155", "#007a55"]) expect(contrast(rgb(text), light)).toBeGreaterThanOrEqual(4.5);
      for (const text of ["#f1f5f9", "#e2e8f0", "#00d492"]) expect(contrast(rgb(text), dark)).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("chips: flag beside the name, status in words, check mark on the chosen one, focus ring, 44 px to tap", async () => {
    show();
    const bar = await screen.findByTestId("country-switcher");
    const uk = within(bar).getByRole("button", { name: /United Kingdom/ });
    const au = within(bar).getByRole("button", { name: /Australia/ });
    expect(within(uk).getByRole("img", { name: "United Kingdom flag" })).toBeInTheDocument();
    expect(uk).toHaveTextContent("Complete");
    expect(au).toHaveTextContent("Ready to set up");
    expect(within(uk).getByTestId("chosen")).toBeInTheDocument();
    expect(within(au).queryByTestId("chosen")).toBeNull();
    for (const chip of [uk, au]) { expect(chip.className).toMatch(/focus-visible:ring-2/); expect(chip.className).toMatch(/min-h-11/); expect(chip).toHaveClass("flag-accent"); }
    expect(bar.className).toMatch(/flex-wrap/);
  });

  it("reduced motion takes the lift away", () => {
    const css = readFileSync("src/index.css", "utf8");
    const rule = css.split(".flag-accent {")[1].split("@media (prefers-reduced-motion: reduce)")[1].split("/* ──")[0];
    expect(rule).toMatch(/\.flag-accent:not\(\[data-off="true"\]\):hover \{\s*transform: none;\s*transition: none;/);
  });
});
