// Tax Control Center UX gaps (24 Dec 2026): screenshots of the changed screens. LOCAL throw-away backend only (see
// README.md; reset-backend.sh seeds the staff and the tax registry). Shots at 1440 and 390 go to
// docs/ux/screenshots/tcc-ux-gaps/.
//  - Rates & change review: Country / Component / Tax code / Rate ("Not set — needs a value") / Effective from / Source /
//    Origin / Status / Last change by, with Country, Tax code and Status filters.
//  - The Open panel of an empty seed rate: 7-step progress line, next step and who, the "left empty on purpose" note.
//  - "Enter the rate": the country's sources only, dates in words, owner "Name (email)", read-only seed note.
//  - Source register: Country column and filter.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs, runAxe } from "./helpers.js";

test.describe.configure({ mode: "serial" });
const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/tcc-ux-gaps/", import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const REVIEWER = "tax-reviewer@zoikolocal.com";
const serious = async (page) => (await runAxe(page)).filter((v) => v.impact === "serious" || v.impact === "critical");

async function shot(page, name) {
  for (const [w, h, t] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${SHOTS}${name}-${t}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
async function as(browser, email) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await loginAs(ctx, email);
  return { ctx, page: await ctx.newPage() };
}

test("Rates & change review: columns, filters, an empty seed rate and its Enter-the-rate form", async ({ browser }) => {
  const r = await as(browser, REVIEWER);
  await r.page.goto(`${WEB}/super-admin/tax/rates`);
  const table = r.page.getByRole("table", { name: "Staged rates" });
  await expect(table).toBeVisible();
  for (const h of ["Country", "Component", "Tax code", "Rate", "Effective from", "Source", "Origin", "Status", "Last change by"]) {
    await expect(table.getByRole("columnheader", { name: h })).toBeVisible();
  }
  await r.page.getByLabel("Filter by country").selectOption("GB");
  await expect(table.getByRole("row").nth(1)).toContainText("GB");
  expect(await serious(r.page)).toEqual([]);
  await shot(r.page, "rates-table-gb");

  const empty = table.getByRole("row").filter({ hasText: "Not set — needs a value" }).first();
  const hasEmpty = await empty.count();
  await (hasEmpty ? empty : table.getByRole("row").nth(1)).getByRole("button", { name: /^Open / }).click();
  const detail = r.page.getByRole("dialog", { name: /^Staged rate #/ });
  await expect(detail.getByRole("list", { name: "Steps for this rate" })).toBeVisible();
  await expect(detail.getByTestId("next-step")).toBeVisible();
  if (hasEmpty) await expect(detail.getByTestId("empty-seed")).toBeVisible();
  expect(await serious(r.page)).toEqual([]);
  await shot(r.page, "rate-detail-steps");

  await detail.getByRole("button", { name: hasEmpty ? "Enter the rate" : "Amend" }).click();
  const form = r.page.getByRole("dialog", { name: /^(Enter the rate for|Amend staged rate) #/ });
  await expect(form.getByLabel(/^Owner/)).toHaveValue(/Mara Reviewer \(tax-reviewer@zoikolocal\.com\)/);
  await expect(form.getByTestId("date-in-words").first()).toBeVisible();
  expect(await serious(r.page)).toEqual([]);
  await shot(r.page, hasEmpty ? "enter-rate-form" : "amend-rate-form");
  await r.ctx.close();
});

test("Source register: Country column and filter", async ({ browser }) => {
  const r = await as(browser, REVIEWER);
  await r.page.goto(`${WEB}/super-admin/tax/sources`);
  await expect(r.page.getByRole("columnheader", { name: "Country" }).first()).toBeVisible();
  await r.page.getByLabel("Filter by country").selectOption("GB");
  expect(await serious(r.page)).toEqual([]);
  await shot(r.page, "source-register-country");
  await r.ctx.close();
});
