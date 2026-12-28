// Tax Control Center polish (items 16-23, 24 Dec 2026): screenshots at 1440 and 390 of the changed screens, saved to
// docs/ux/screenshots/tcc-polish/. LOCAL throw-away backend only (reset-backend.sh: synthetic staff, seeded registry).
//
// What is real and what is stubbed: the seed has no published rate, no decided change and runs with MFA ON (for the MFA
// journeys), and publishing here would need an MFA enrolment. So three states are shown by stubbing ONLY these API
// responses in the browser (page.route), with values copied from the 24 Dec production case (UK 20%, version #1):
//   - item 16: the staged-rates list + comparison for one published rate (the "This is the active rate" panel);
//   - item 19: /approvals-history (the Decided tab);
//   - item 20: /readiness with staff_mfa_switched_off true (amber) — the red state is the real backend (MFA on).
// Everything else (rates table, flags, filters, source monitoring, rule packs) is the real local backend.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs, runAxe } from "./helpers.js";

test.describe.configure({ mode: "serial" });
const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/tcc-polish/", import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const REVIEWER = "tax-reviewer@zoikolocal.com";
const serious = async (page) => (await runAxe(page)).filter((v) => v.impact === "serious" || v.impact === "critical");
const json = (body) => (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });

async function shot(page, name, { full = false } = {}) {
  for (const [w, h, t] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${SHOTS}${name}-${t}.png`, fullPage: full });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
async function as(browser, email) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await loginAs(ctx, email);
  return { ctx, page: await ctx.newPage() };
}

test("17/18 Rates table: one-line rows, 'Not set' in amber, flags as images", async ({ browser }) => {
  const r = await as(browser, REVIEWER);
  await r.page.goto(`${WEB}/super-admin/tax/rates`);
  const table = r.page.getByRole("table", { name: "Staged rates" });
  await expect(table).toBeVisible();
  await expect(table.locator("img[data-flag]").first()).toBeVisible();
  await expect(table.getByText(/\p{Regional_Indicator}/u)).toHaveCount(0);
  // Row height at 1440: each row at most two lines of body text (about 2 × 20 px plus padding and the muted sub-line).
  const heights = await table.locator("tbody tr").evaluateAll((rows) => rows.slice(0, 15).map((tr) => tr.getBoundingClientRect().height));
  expect(heights.length).toBeGreaterThan(0);
  expect(Math.max(...heights)).toBeLessThanOrEqual(76);
  expect(await serious(r.page)).toEqual([]);
  await shot(r.page, "rates-table");
  await r.page.getByLabel("Filter by country").selectOption("GB");
  await expect(r.page.getByLabel("Filter by country").locator("option:checked")).toHaveText("United Kingdom (GB)");
  await shot(r.page, "rates-table-gb-filter");
  await r.ctx.close();
});

test("16 Published rate panel: 'This is the active rate' (stubbed published rate)", async ({ browser }) => {
  const r = await as(browser, REVIEWER);
  const row = {
    id: 1, origin: "MANUAL", component_id: 1, component_code: "GB-VAT", component_name: "UK VAT", tax_code: "standard",
    tax_code_name: "Standard rate", product_scope: "GENERAL", rate_kind: "STANDARD", rate_percent: "20.000000", valid_from: "2011-01-04",
    valid_to: null, owner: "Tax compliance operations", source_revision_id: 1, status: "PUBLISHED", published_rate_version_id: 1,
    source: { id: 1, handoff_ref: "UK-01", title: "VAT rates on different goods and services (GOV.UK guidance)" },
    country_code: "GB", country_name: "United Kingdom", jurisdiction_code: "GB", jurisdiction_name: "United Kingdom",
    last_change: { by: "Chen Publisher (tax-publisher@zoikolocal.com)", at: "2026-12-24T10:05:00Z" },
  };
  await r.page.route(/\/tax-registry\/staged-rates(\?.*)?$/, json({ items: [row], next_cursor: null }));
  await r.page.route(/\/tax-registry\/staged-rates\/1(\?.*)?$/, json(row));
  await r.page.route(/\/tax-registry\/staged-rates\/1\/comparison(\?.*)?$/, json({
    staged: row, component: { code: "GB-VAT", tax_type: "VAT", jurisdiction_code: "GB", jurisdiction_name: "United Kingdom" },
    superseded: null, overlapping_active: [], active_for_key: [], errors: [], conflicts: [], warnings: [], published_version_id: 1,
    source: row.source, published_version: { id: 1, status: "ACTIVE", published_at: "2026-12-24T10:05:00Z",
      published_by_label: "Chen Publisher (tax-publisher@zoikolocal.com)" },
  }));
  await r.page.goto(`${WEB}/super-admin/tax/rates`);
  await r.page.getByRole("table", { name: "Staged rates" }).getByRole("button", { name: /^Open / }).first().click();
  const card = r.page.getByTestId("published-card");
  await expect(card).toContainText("This is the active rate — version #1, published");
  await expect(card).toContainText("by Chen Publisher (tax-publisher@zoikolocal.com)");
  await card.scrollIntoViewIfNeeded();
  expect(await serious(r.page)).toEqual([]);
  await shot(r.page, "published-rate-panel");
  await r.ctx.close();
});

test("19 Approvals inbox: Waiting · Decided (stubbed history)", async ({ browser }) => {
  const r = await as(browser, REVIEWER);
  await r.page.route(/\/tax-registry\/approvals-history(\?.*)?$/, json({ next_cursor: null, items: [
    { kind: "staged_rate", id: 1, title: "GB-VAT standard/GENERAL 20% from 2011-01-04", value: "20%", outcome: "PUBLISHED",
      decided_by: 3, decided_by_label: "Chen Publisher (tax-publisher@zoikolocal.com)", decided_at: "2026-12-24T10:05:00Z",
      reason: "Publishing the HMRC standard rate checked against UK-01", submitted_by_label: "Mara Reviewer (tax-reviewer@zoikolocal.com)" },
    { kind: "staged_rate", id: 1, title: "GB-VAT standard/GENERAL 20% from 2011-01-04", value: "20%", outcome: "APPROVED",
      decided_by: 3, decided_by_label: "Chen Publisher (tax-publisher@zoikolocal.com)", decided_at: "2026-12-24T10:01:00Z",
      reason: "Matches HMRC VAT notice 700, section 3", submitted_by_label: "Mara Reviewer (tax-reviewer@zoikolocal.com)" },
    { kind: "rule_pack", id: 1, title: "Rule pack GB-VAT-DOMESTIC-SERVICES v1", value: "v1", outcome: "APPROVED", decided_by: 3,
      decided_by_label: "Chen Publisher (tax-publisher@zoikolocal.com)", decided_at: "2026-12-20T15:30:00Z", reason: null },
  ] }));
  await r.page.goto(`${WEB}/super-admin/tax/inbox`);
  const tabs = r.page.getByRole("tablist", { name: "Approvals" });
  await expect(tabs.getByRole("tab", { name: /Waiting/ })).toHaveAttribute("aria-selected", "true");
  await shot(r.page, "inbox-waiting");
  await tabs.getByRole("tab", { name: "Decided" }).click();
  await expect(r.page.getByTestId("decided-item").first()).toContainText("Chen Publisher (tax-publisher@zoikolocal.com)");
  expect(await serious(r.page)).toEqual([]);
  await shot(r.page, "inbox-decided");
  await r.ctx.close();
});

test("20 Overview: red when MFA is on and the check fails (real), amber when MFA is switched off (stubbed)", async ({ browser }) => {
  const r = await as(browser, REVIEWER);
  await r.page.goto(`${WEB}/super-admin/tax/overview`);
  await expect(r.page.getByText("Two-person publishing")).toBeVisible();
  await shot(r.page, "overview-mfa-on");
  await r.page.route(/\/tax-registry\/readiness(\?.*)?$/, json({ step_up_required: true, active_reviewers: 1, active_publishers: 1,
    publishers_with_mfa: 0, reviewers_with_mfa: 0, ready: false, staff_mfa_switched_off: true }));
  await r.page.reload();
  await expect(r.page.getByText("MFA is switched off on this server — publishing works now, but this check must pass before go-live.")).toBeVisible();
  expect(await serious(r.page)).toEqual([]);
  await shot(r.page, "overview-mfa-off-amber");
  await r.ctx.close();
});

test("21 Source monitoring: tier labels, dates without seconds, reminders wording", async ({ browser }) => {
  const r = await as(browser, REVIEWER);
  await r.page.goto(`${WEB}/super-admin/tax/source-monitoring`);
  await expect(r.page.getByRole("heading", { name: "Revalidation due" })).toBeVisible();
  await expect(r.page.getByText(/National vat gst/)).toHaveCount(0);
  expect(await serious(r.page)).toEqual([]);
  await shot(r.page, "source-monitoring", { full: true });
  await r.ctx.close();
});

test("22/23 Rule packs: runs code, newer code, facts in words, markets", async ({ browser }) => {
  const r = await as(browser, REVIEWER);
  await r.page.goto(`${WEB}/super-admin/tax/rule-packs`);
  await expect(r.page.getByRole("heading", { name: "Available in code" })).toBeVisible();
  await r.page.waitForTimeout(800);
  expect(await serious(r.page)).toEqual([]);
  await shot(r.page, "rule-packs", { full: true });
  const open = r.page.getByRole("table", { name: "Rule-pack registry versions" }).getByRole("button", { name: /^Open / });
  if (await open.count()) {
    await open.first().click();
    await expect(r.page.getByRole("dialog")).toBeVisible();
    await expect(r.page.getByRole("dialog").getByText("Runs code")).toBeVisible();
    expect(await serious(r.page)).toEqual([]);
    await shot(r.page, "rule-pack-detail");
  }
  await r.ctx.close();
});

test("18 Country cells on Source register, Market availability and Jurisdictions & rates", async ({ browser }) => {
  const r = await as(browser, REVIEWER);
  for (const [section, name] of [["sources", "source-register"], ["availability", "market-availability"], ["explorer", "jurisdictions"]]) {
    await r.page.goto(`${WEB}/super-admin/tax/${section}`);
    await r.page.waitForLoadState("networkidle");
    // The local seed has no market-availability versions; the other two screens must show flags.
    if (section !== "availability") await expect(r.page.locator("img[data-flag], [data-flag-fallback]").first()).toBeVisible();
    expect(await serious(r.page)).toEqual([]);
    await shot(r.page, `${name}-flags`);
  }
  await r.ctx.close();
});
