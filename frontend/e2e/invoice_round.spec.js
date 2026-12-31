// Invoice PDF and email round, items 365 to 367 (31 Dec 2026): the warnings before an invoice is issued or emailed, light and dark, 1440 and 390.
// LOCAL throw-away backend only (see README.md), prepared with a company called "NA" and its draft (E2E_DRAFT, E2E_ENTITY, E2E_CUSTOMER,
// E2E_PRODUCT). TCC_SHOTS=before|after picks the folder.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs, runAxe } from "./helpers.js";

const PHASE = process.env.TCC_SHOTS || "after";
const NEW = PHASE === "after";
const SHOTS = process.env.TCC_SHOTS_DIR || fileURLToPath(new URL(`../../docs/ux/screenshots/invoice-round/${PHASE}/`, import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const ORG = "org-admin@zoikolocal.com";
const { E2E_DRAFT: DRAFT = "1", E2E_ENTITY: ENTITY = "1", E2E_CUSTOMER: CUSTOMER = "1", E2E_PRODUCT: PRODUCT = "1" } = process.env;
const BOX = "[data-testid=issue-warnings]";

const wizard = async (p) => {
  await p.evaluate(([entity, customer, product]) => {
    const key = "zoiko_invoice_draft_v1";
    const line = { product_id: product, description: "Product licence", quantity: 1, unit_price: 1299, discount_percentage: 0, tax_percentage: 18, tax_amount: 233.82, total: 1532.82 };
    localStorage.setItem(key, JSON.stringify({ savedAt: Date.now(), step: 7, lineItems: [line], shippingAmount: 0, roundOff: 0,
      form: { customer_id: customer, customer_name: "Demo buyer", seller_entity_id: entity, seller_picked: true, currency: "INR", issue_date: "2026-12-31", due_date: "2027-01-30", payment_terms: "net_30" } }));
  }, [Number(ENTITY), Number(CUSTOMER), Number(PRODUCT)]);
  await p.reload();
  await p.getByRole("button", { name: "Resume draft" }).click();
  await p.getByText("Ready to Save").waitFor();
};
const VIEWS = [
  { name: "send-dialog", path: `/billing/invoices/${DRAFT}`, keys: ["name", "hsn", "reply"], open: (p) => p.getByRole("button", { name: /^(Send|Send Email|Email|Send invoice)$/i }).first().click() },
  { name: "issue-dialog", path: `/billing/invoices/${DRAFT}`, open: (p) => p.getByRole("button", { name: /^Finalize$/ }).first().click() },
  { name: "wizard-save", path: "/billing/invoices/create", open: wizard },
  { name: "ready-to-invoice", path: `/billing/tax/governance/entities?entity=${ENTITY}`, part: "[data-testid=ready-to-invoice]", open: async (p) => {
    const box = p.locator(`[data-testid=ready-to-invoice][data-entity="${ENTITY}"]`); await box.waitFor();
    await box.evaluate((e) => { e.open = true; e.scrollIntoView({ block: "center" }); });
    if (NEW) { await expect(box).toContainText('Company name looks like a placeholder ("NA")'); await expect(box).toContainText("No billing email yet"); } } },
];

for (const view of VIEWS) {
  test(`shots ${view.name}`, async ({ browser }) => {
    test.setTimeout(110_000);
    const problems = [];
    for (const theme of ["light", "dark"]) for (const width of [1440, 390]) {
      const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 }, reducedMotion: "reduce" });
      await loginAs(ctx, ORG);
      await ctx.addInitScript((dark) => localStorage.setItem("zoiko-billing-dark-mode", String(dark)), theme === "dark");
      const page = await ctx.newPage();
      await page.goto(`${WEB}${view.path}`);
      await page.locator("h1:visible, h2:visible, main button:visible").first().waitFor({ timeout: 25_000 });
      await page.waitForLoadState("networkidle", { timeout: 4_000 }).catch(() => {});
      await view.open(page);
      if (NEW && !view.part) {
        const box = page.locator(BOX).first();
        await box.waitFor();
        await box.evaluate((e) => e.scrollIntoView({ block: "center" }));
        for (const words of ["looks like a placeholder", "No HSN/SAC code", "no billing email"]) await expect(box).toContainText(words);
        await box.getByRole("link").first().focus();
        await expect(box.getByRole("link").first()).toBeFocused();
      }
      await page.waitForTimeout(500);
      if (NEW) {
        for (const v of await runAxe(page, { include: view.part || BOX })) problems.push(`${theme} ${width}: ${v.id} ${v.nodes.map((n) => `${n.target} ${n.why}`).join(" | ")}`);
        if (await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)) problems.push(`${theme} ${width}: the page scrolls sideways`);
      }
      await page.screenshot({ path: `${SHOTS}/${view.name}-${theme}-${width}.png` });
      await ctx.close();
    }
    expect(problems).toEqual([]);
  });
}
