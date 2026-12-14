// UX review form probe (14 Dec). LOCAL ONLY, synthetic world (see ux-walkthrough.e2e.js). For each tenant screen that
// opens a form from an "Add / Record / Propose / New / Request" button it records: the fields (label, control,
// required), what happens on an empty submit, on 300-character text, whether Esc closes the dialog, and the keyboard
// tab order. Results go to docs/ux/forms.json. Nothing is deleted; a synthetic database is written to.
import { test } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { loginAs } from "./helpers.js";

const OUT = fileURLToPath(new URL("../../docs/ux/", import.meta.url));
const D = "zoikolocal.com";
const SCREENS = [
  ["org-admin", "gov-entities", "/billing/tax/governance/entities"],
  ["billing", "gov-registrations", "/billing/tax/governance/registrations"],
  ["billing", "gov-activations", "/billing/tax/governance/activations"],
  ["org-admin", "gov-regime", "/billing/tax/governance/regime"],
  ["billing", "gov-classification", "/billing/tax/governance/classification"],
  ["billing", "gov-india-evidence", "/billing/tax/governance/india-evidence"],
  ["billing", "gov-providers", "/billing/tax/governance/providers"],
  ["org-admin", "org-accounting-export", "/organization-admin/accounting-export"],
  ["org-admin", "org-stripe", "/organization-admin/stripe-onboarding"],
  ["billing", "customers-list", "/billing/customers"],
  ["billing", "products-list", "/billing/products"],
  ["billing", "invoice-create", "/billing/invoices/create"],
  ["billing", "quotation-create", "/billing/quotations/create"],
];
const OPENERS = /^(add|record|propose|new|create|request)\b/i;
const results = [];

async function describeDialog(page) {
  return page.evaluate(() => {
    const dlg = document.querySelector('[role="dialog"]');
    if (!dlg) return null;
    const fields = [...dlg.querySelectorAll("input,select,textarea")].filter((e) => e.type !== "hidden").map((e) => {
      const id = e.id;
      const label = (id && dlg.querySelector(`label[for="${CSS.escape(id)}"]`)?.textContent) || e.getAttribute("aria-label") || e.placeholder || "";
      return { label: label.trim().slice(0, 60), tag: e.tagName.toLowerCase(), type: e.type, role: e.getAttribute("role") || "", required: e.required, maxlength: e.maxLength > 0 ? e.maxLength : null };
    });
    const alerts = [...dlg.querySelectorAll('[role="alert"],.text-red-600,.text-red-500,.text-red-700')].map((a) => a.textContent.trim()).filter(Boolean);
    const native = [...dlg.querySelectorAll("input,select,textarea")].map((e) => e.validationMessage).filter(Boolean);
    return { title: dlg.querySelector("h2,h3")?.textContent?.trim() || "", fields, alerts, native, buttons: [...dlg.querySelectorAll("button")].map((b) => b.textContent.trim()).filter(Boolean) };
  });
}

test("probe the forms", async ({ browser }) => {
  test.setTimeout(60 * 60 * 1000);
  mkdirSync(`${OUT}screenshots/forms`, { recursive: true });
  for (const [role, id, path] of SCREENS) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await loginAs(context, `${role}@${D}`);
    const page = await context.newPage();
    page.setDefaultTimeout(2500);
    const errors = [];
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 160)); });
    await page.goto(path, { waitUntil: "domcontentloaded" });
    await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
    const names = await page.getByRole("button").evaluateAll((els) => els.map((e) => e.textContent.trim()).filter(Boolean));
    const openers = [...new Set(names.filter((n) => OPENERS.test(n)))].slice(0, 4);
    const rec = { screen: id, role, path, openers, forms: [] };
    for (const name of openers) {
      const f = { opener: name };
      try {
        await page.getByRole("button", { name, exact: true }).first().click({ timeout: 4000 });
        await page.waitForTimeout(500);
        f.opened = await describeDialog(page);
        if (f.opened) {
          await page.screenshot({ path: `${OUT}screenshots/forms/${id}-${name.replace(/\W+/g, "_")}.png` });
          const submit = page.locator('[role="dialog"] button[type="submit"], [role="dialog"] button:has-text("Save"), [role="dialog"] button:has-text("Record"), [role="dialog"] button:has-text("Add"), [role="dialog"] button:has-text("Propose"), [role="dialog"] button:has-text("Create"), [role="dialog"] button:has-text("Request")').last();
          await submit.click({ timeout: 3000 }).catch(() => {});
          await page.waitForTimeout(500);
          f.emptySubmit = await describeDialog(page);
          // tab order of the first controls
          await page.keyboard.press("Tab");
          f.tabOrder = [];
          for (let i = 0; i < 8; i += 1) {
            f.tabOrder.push(await page.evaluate(() => { const a = document.activeElement; return `${a.tagName.toLowerCase()}:${(a.getAttribute("aria-label") || a.id || a.textContent || "").trim().slice(0, 24)}`; }));
            await page.keyboard.press("Tab");
          }
          // long text in every plain text input, then submit
          const inputs = page.locator('[role="dialog"] input[type="text"], [role="dialog"] input:not([type]), [role="dialog"] textarea');
          const count = await inputs.count();
          for (let i = 0; i < count; i += 1) await inputs.nth(i).fill("x".repeat(300)).catch(() => {});
          await submit.click({ timeout: 3000 }).catch(() => {});
          await page.waitForTimeout(700);
          f.longTextSubmit = await describeDialog(page);
          await page.keyboard.press("Escape");
          await page.waitForTimeout(300);
          f.escCloses = (await page.locator('[role="dialog"]').count()) === 0;
          if (!f.escCloses) await page.locator('[role="dialog"] button:has-text("Cancel"), [role="dialog"] button[aria-label*="lose"]').first().click({ timeout: 2000 }).catch(() => {});
        }
      } catch (e) { f.error = String(e).slice(0, 160); }
      rec.forms.push(f);
    }
    rec.consoleErrors = errors;
    results.push(rec);
    await context.close();
    writeFileSync(`${OUT}forms.json`, JSON.stringify(results, null, 1));
  }
});
