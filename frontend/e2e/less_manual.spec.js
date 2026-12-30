// Items 203-235 (29 Dec 2026): screenshots at 1440 and 390 (1280 too where there is a list), and a check that no page or list
// scrolls sideways. LOCAL throw-away backend only (see README.md).
// TCC_SHOTS=before|after picks the folder under docs/ux/screenshots/less-manual/. "before" is the app as items 178-202 left it.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs } from "./helpers.js";

const PHASE = process.env.TCC_SHOTS || "after";
const NEW = PHASE === "after";
const SHOTS = process.env.TCC_SHOTS_DIR || fileURLToPath(new URL(`../../docs/ux/screenshots/less-manual/${PHASE}/`, import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const ALL = [1440, 1280, 390], TWO = [1440, 390];
const u = (n) => `${n}@zoikolocal.com`;
const ORG = u("org-admin"), FA = u("finance"), PUBLISHER = u("tax-publisher"), ADMIN = u("platform-admin"), ADMIN2 = u("platform-admin2"), TENANT = u("tenant-tax-approver");
const SETUP = "/billing/tax/governance/country-setup", TCC = "/super-admin/tax/";

const settle = (p, ms = 1500) => p.waitForTimeout(ms);
const top = (l) => l.evaluate((e) => e.scrollIntoView({ block: "start" }), null, { timeout: 10_000 });
const button = (root, name) => root.getByRole("button", { name }).first();
const dialog = (p) => p.getByRole("dialog").last();
const step = (p, n) => p.getByTestId(`setup-step-${n}`);
/** Opens Australia for one company: by link in the new screen, by its pickers in the older one. Entity 3 is Test AU Pty Ltd (seeded). */
async function au(p, company, n) {
  if (NEW) { await p.goto(`${WEB}${SETUP}?country=AU&entity=${company === "Test AU" ? 3 : 4}${n ? `&step=${n}` : ""}`); await step(p, 7).waitFor({ timeout: 30_000 }); return settle(p); }
  await button(p, /Australia/).click();
  await settle(p);
  const pick = p.getByLabel(/^(Which company|Company)/).first();
  if (await pick.count()) {
    const value = await pick.locator("option").filter({ hasText: company }).first().getAttribute("value", { timeout: 5_000 }).catch(() => null);
    if (value) await pick.selectOption(value, { force: true, timeout: 10_000 }).catch(() => {});
    await settle(p);
  }
}
const at = (n, company = "Test AU") => async (p) => {
  await au(p, company, n);
  if (NEW && n !== 7) return;                                // the link itself opens the step and scrolls to it; step 7 loads more below
  const head = step(p, n).getByRole("button").first();
  if ((await head.getAttribute("aria-expanded")) === "false") await head.click();
  await top(step(p, n));
};

const VIEWS = [
  { name: "203-218-setup-top", path: SETUP, who: ORG, sizes: ALL, open: (p) => au(p, "Test AU") },
  { name: "204-211-company-form", path: SETUP, who: ORG, sizes: TWO, open: async (p) => {
    await au(p, "Test AU");
    const add = step(p, 2).getByRole("button", { name: /^Add a company/ }).first();
    if (!(await add.count())) await step(p, 2).getByRole("button", { name: /Company/ }).first().click();
    await add.click({ timeout: 10_000 });
    await settle(p, 600); await top(step(p, 2));
  } },
  { name: "217-products", path: SETUP, who: ORG, sizes: ALL, open: at(5) },
  { name: "214-216-customers", path: SETUP, who: ORG, sizes: ALL, open: at(6) },
  { name: "224-231-step-7-waiting", path: SETUP, who: ORG, sizes: TWO, open: at(7) },
  { name: "219-customer-form", unlimited: true, path: `/billing/customers${NEW ? "?new=1&country=AU&currency=AUD" : ""}`, who: ORG, sizes: TWO, open: async (p) => { if (!NEW) await button(p, /(Add|New) customer/i).click(); await settle(p); await top(dialog(p).getByText(/^(Addresses|Billing address)/i).first()).catch(() => {}); } },
  { name: "213-product-form", path: "/billing/products", who: ORG, sizes: TWO, open: async (p) => { await button(p, /(Add|New) product/i).click(); await settle(p);
    const seller = dialog(p).getByLabel(/^Sold by/).first();
    await seller.selectOption(await seller.locator("option").filter({ hasText: "Test AU" }).first().getAttribute("value")).catch(() => {});
    await top(seller); } },
  { name: "228-finance-approvals", path: "/billing/approvals", who: FA, sizes: ALL },
  ...(NEW ? [
    { name: "211-legal-entity-check", path: "/billing/tax/governance/entities", who: ORG, sizes: TWO, open: async (p) => {
      await button(p, "Add entity").click();
      await dialog(p).getByLabel("Entity code").fill("UK2");
      await dialog(p).getByLabel("Legal name").fill("Example Two Ltd");
      await dialog(p).getByRole("combobox", { name: "Country" }).fill("United Kingdom");
      await p.getByRole("option", { name: /United Kingdom/ }).first().click();
      for (const [label, value] of [["Street address", "10 Example Street"], ["Town or city", "London"], ["Postcode", "EC1A 1AA"], ["Contact email (optional)", "billing@two.example.com"]]) await dialog(p).getByLabel(label).fill(value);
      await dialog(p).getByRole("button", { name: "Check and add" }).click();
      await p.getByTestId("entity-summary").waitFor();
    } },
    { name: "234-mode-change-decision", path: "/billing/approvals", who: FA, sizes: TWO, open: async (p) => {
      await button(p, /^Review Change how a tax provider is used/).click();
      await p.getByTestId("review-drawer").getByRole("button", { name: /^Approve/ }).click();
    } },
    { name: "234-tax-location", path: "/billing/approvals", who: FA, sizes: TWO, open: (p) => button(p, /^Review Tax location set by hand/).click() },
  ] : []),
  { name: "231-tenant-approvals", path: "/super-admin/tax-approvals", who: TENANT, sizes: ALL },
  { name: "233-rollout", path: "/super-admin/rollout-controls", who: ADMIN2, sizes: ALL, full: true },
  { name: "229-pilot-company", path: "/super-admin/pilot-readiness", who: PUBLISHER, sizes: TWO, open: async (p) => { await button(p, "Australia").click(); await settle(p); }, full: true },
  { name: "223-inbox-batch", path: `${TCC}inbox`, who: PUBLISHER, sizes: ALL },
  { name: "230-availability", path: `${TCC}availability`, who: PUBLISHER, sizes: ALL },
  ...(NEW ? [
    { name: "221-my-actions-company", path: "/billing/my-actions", who: ORG, sizes: ALL },
    { name: "221-my-actions-approver", path: "/billing/my-actions", who: FA, sizes: ALL },
    { name: "221-my-actions-staff", path: "/super-admin/my-actions", who: ADMIN2, sizes: ALL },
    { name: "233-rollout-advanced", path: "/super-admin/rollout-controls?view=advanced", who: ADMIN, sizes: TWO },
  ] : []),
  // run on its own after the switch is turned off for the organization
  { name: "225-ask-zoiko", path: SETUP, who: ORG, sizes: TWO, open: at(7, "Second AU") },
];

for (const view of VIEWS) {
  test(view.name, async ({ browser }) => {
    test.setTimeout(150_000);
    const problems = [];
    for (const width of view.sizes) {
      const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 } });
      await loginAs(ctx, view.who);
      const page = await ctx.newPage();
      // the demo organization has no plan: without its limit the page behaves as on an unlimited plan, so the form can be shown
      if (view.unlimited) await page.route("**/plan-limits*", (r) => r.abort());
      for (let tries = 0; tries < 3; tries += 1) {
        await page.goto(`${WEB}${view.path}`);
        if (await page.locator("main h1, main h2").first().waitFor({ timeout: 25_000 }).then(() => true, () => false)) break;
      }
      await page.waitForLoadState("networkidle", { timeout: 4_000 }).catch(() => {});
      await settle(page, 800);
      if (view.open) { await view.open(page); await settle(page, 700); }
      if (view.full) {
        const height = await page.evaluate(() => Math.ceil(Math.max(...[...document.querySelectorAll("main section")].map((e) => e.getBoundingClientRect().bottom + window.scrollY)) + 40));
        await page.setViewportSize({ width, height: Math.max(700, Math.min(height, 6000)) });
        await settle(page, 600);
      }
      const wide = await page.evaluate(() => {
        const over = (e) => e.scrollWidth > e.clientWidth + 1;
        const bad = over(document.documentElement) ? ["page"] : [];
        if (document.documentElement.scrollTop) bad.push("the shell itself scrolled");      // only the area under the top bar may scroll
        for (const e of document.querySelectorAll("main .overflow-x-auto")) if (e.querySelector("table") && over(e)) bad.push(`list +${e.scrollWidth - e.clientWidth}`);
        const root = [...document.querySelectorAll('[role="dialog"]')].pop() || document.querySelector("main");
        for (const e of root.querySelectorAll("*")) {
          const r = e.getBoundingClientRect();
          if (r.width && r.right > window.innerWidth + 1 && !e.closest(".overflow-x-auto, .sr-only, nav, pre") && e.children.length === 0) bad.push(`${e.tagName} ${String(e.textContent).slice(0, 40)}`);
        }
        return bad.slice(0, 5);
      });
      if (wide.length) problems.push(`${width}: ${wide.join(" | ")}`);
      await page.screenshot({ path: `${SHOTS}/${view.name}-${width}.png` });
      await ctx.close();
    }
    if (NEW) expect(problems).toEqual([]); else console.log(view.name, problems);
  });
}
