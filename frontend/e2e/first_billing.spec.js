// Items 378 and 379 (31 Dec 2026): Create subscription chooses nothing itself, a test organization can't be invoiced, the amount is
// confirmed first; Zoiko's system health is on the Super Admin dashboard only. Light and dark, 1440 and 390.
// LOCAL throw-away backend only (see README.md), with two active plans and a Sandbox organization "Test Mobile UK" (with its commercial account) next to the demo one.
import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { WEB, loginAs, runAxe } from "./helpers.js";

const SHOTS = process.env.TCC_SHOTS_DIR || fileURLToPath(new URL("../test-results/first-billing/", import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const STAFF = process.env.E2E_STAFF || "platform-admin@zoikolocal.com";

for (const theme of ["light", "dark"]) for (const width of [1440, 390]) {
  const open = async (browser, who, path) => {
    const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 }, reducedMotion: "reduce" });
    await loginAs(ctx, who);
    await ctx.addInitScript((dark) => localStorage.setItem("zoiko-billing-dark-mode", String(dark)), theme === "dark");
    const page = await ctx.newPage();
    await page.goto(`${WEB}${path}`);
    return page;
  };

  test(`create subscription ${theme} ${width}`, async ({ browser }) => {
    test.setTimeout(60_000);
    const page = await open(browser, STAFF, "/super-admin/commercial/subscriptions");
    const sent = [];
    page.on("request", (r) => { if (r.method() === "POST" && /commercial-subscriptions/.test(r.url())) sent.push(r.url()); });
    await page.getByRole("button", { name: "Create subscription" }).first().click();
    const dialog = page.getByRole("dialog").first();
    await dialog.getByLabel(/^Plan/).selectOption({ index: 1 });
    await dialog.getByLabel(/Initial status/).selectOption("active");
    const pick = async (name) => dialog.getByLabel(/^Organization/).selectOption(await dialog.getByRole("option", { name }).getAttribute("value"));
    await pick(/Test Mobile UK/);
    await expect(dialog.getByRole("status").filter({ hasText: /Sandbox/ })).toBeVisible();
    await expect(dialog.getByLabel(/raise the first platform invoice/i)).toBeDisabled();
    await page.screenshot({ path: `${SHOTS}/create-sandbox-${theme}-${width}.png` });
    await pick(/Local Demo/);
    await expect(dialog.getByText(/First invoice: \$/)).toBeVisible();
    for (const r of await dialog.getByRole("radio").all()) await expect(r).not.toBeChecked();
    const bad = (await runAxe(page, { include: "[role=dialog]" })).map((v) => `${v.id} ${v.nodes.map((n) => `${n.target} ${n.why}`).join(" | ")}`);
    await dialog.getByLabel(/raise the first platform invoice/i).check();
    await dialog.getByRole("button", { name: "Create subscription" }).click();
    await expect(page.getByRole("button", { name: "Raise the invoice" })).toBeVisible();
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${SHOTS}/confirm-${theme}-${width}.png` });
    expect(sent).toEqual([]);                                             // nothing is sent before the amount is confirmed
    expect(bad).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)).toBe(false);
    await page.context().close();
  });

  test(`health ${theme} ${width}`, async ({ browser }) => {
    test.setTimeout(60_000);
    const page = await open(browser, "org-admin@zoikolocal.com", "/billing/dashboard");
    const asked = [];
    page.on("request", (r) => { if (/settings\/health/.test(r.url())) asked.push(r.url()); });
    await page.reload();
    await page.getByText(/Billing activity|Total Revenue/).first().waitFor({ timeout: 25_000 });
    for (let i = 0; i < 6; i += 1) { await page.mouse.wheel(0, 1200); await page.waitForTimeout(250); }
    await expect(page.getByText(/System Health|system component/)).toHaveCount(0);
    expect(asked).toEqual([]);
    await page.screenshot({ path: `${SHOTS}/company-dashboard-${theme}-${width}.png`, fullPage: true });
    await page.context().close();
  });
}
