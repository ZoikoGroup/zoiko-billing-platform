// Tax overview redesign (24 Dec 2026): UI only. LOCAL throw-away backend only (see e2e/README.md; reset-backend.sh seeds the orgs).
// Screenshots at 1440px and 375px go to docs/ux/screenshots/tax-overview-redesign/after/. No horizontal page scroll at 375/768/1280/1440.
import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { loginAs, runAxe } from "./helpers.js";

test.describe.configure({ mode: "serial" });
const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/tax-overview-redesign/after/", import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const WITH_FA = "org-admin@zoikolocal.com", IN_ADMIN = "admin@pr202-in.example.com", US_ADMIN = "admin@pr202-us.example.com";
const clean = (v) => v.filter((x) => x.impact === "serious" || x.impact === "critical");

async function open(browser, email, path) {
  const ctx = await browser.newContext();
  await loginAs(ctx, email);
  const page = await ctx.newPage();
  await page.goto(path);
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
  return { ctx, page };
}
async function shot(page, name) {
  for (const [w, tag] of [[1440, "1440"], [375, "375"]]) {
    await page.setViewportSize({ width: w, height: 900 });
    await page.waitForTimeout(300);
    // The app scrolls inside its main area, so grow the window to the tallest scrolling content instead of using fullPage.
    const h = await page.evaluate(() => Math.max(document.documentElement.scrollHeight, ...[...document.querySelectorAll("*")]
      .filter((e) => ["auto", "scroll"].includes(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight)
      .map((e) => e.scrollHeight + e.getBoundingClientRect().top)));
    await page.setViewportSize({ width: w, height: Math.min(Math.max(900, Math.ceil(h) + 24), 5000) });
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${SHOTS}${name}-${tag}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}

for (const [label, email, name] of [["governed org", WITH_FA, "overview-governed"], ["legacy org", IN_ADMIN, "overview-legacy"], ["incomplete entity (NA)", US_ADMIN, "overview-incomplete"]]) {
  test(`Overview, ${label}: loads, no horizontal scroll at four widths, axe clean`, async ({ browser }) => {
    const { ctx, page } = await open(browser, email, "/billing/tax/governance/overview");
    await expect(page.getByRole("heading", { level: 1, name: "Tax overview" })).toBeVisible();
    await expect(page.getByTestId("kpi-strip")).toBeVisible();
    await expect(page.getByText(/steps done/).first()).toBeVisible();
    for (const w of [375, 768, 1280, 1440]) {
      await page.setViewportSize({ width: w, height: 900 });
      await page.waitForTimeout(200);
      const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(over, `horizontal overflow at ${w}px`).toBeLessThanOrEqual(0);
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    expect(clean(await runAxe(page))).toEqual([]);
    await shot(page, name);
    await ctx.close();
  });
}

test("How tax works opens from the button and Escape closes it, returning focus; a sub-page shows the secondary list", async ({ browser }) => {
  const { ctx, page } = await open(browser, WITH_FA, "/billing/tax/governance/overview");
  const button = page.getByRole("button", { name: "How tax works" });
  await button.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "How tax works" })).toBeVisible();
  await shot(page, "how-tax-works");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(button).toBeFocused();
  await page.goto("/billing/tax/governance/registrations");
  await expect(page.getByRole("navigation", { name: "Setup pages" }).getByRole("link", { name: "Registrations" })).toHaveAttribute("aria-current", "page");
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "subpage-registrations");
  await ctx.close();
});
