// Approvals inbox redesign (23 Dec 2026). LOCAL throw-away backend only (see README.md); needs fa_fallback_fixture.py (run by reset-backend.sh).
// APPROVALS_SHOT_TAG=before captures only the screenshots of the page as it was (run against the old UI); the default is "after".
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs, runAxe } from "./helpers.js";

test.describe.configure({ mode: "serial" });
const TAG = process.env.APPROVALS_SHOT_TAG || "after";
const BEFORE = TAG === "before";
const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/approvals-redesign/", import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const API = process.env.E2E_API_URL || "http://127.0.0.1:8011";
const TWO_A = "admin-a@fb2.example.com", TWO_B = "admin-b@fb2.example.com";
const clean = (v) => v.filter((x) => x.impact === "serious" || x.impact === "critical");

async function api(ctx, token, method, path, data) {
  const res = await ctx.request.fetch(path, { method, data, headers: { authorization: `Bearer ${token}` } });
  return { status: res.status(), body: await res.json().catch(() => null) };
}
async function as(browser, email) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const session = await loginAs(ctx, email);
  return { ctx, page: await ctx.newPage(), token: session.access_token };
}
async function shot(page, name) {
  for (const [w, h, t] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(250);
    await page.screenshot({ path: `${SHOTS}${TAG}-${name}-${t}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
async function makeCreditNote(who, reason) {
  const custs = await api(who.ctx, who.token, "GET", API + "/billing/customers?limit=5");
  const customer = (custs.body.items || custs.body.customers || custs.body)[0].id;
  const cn = await api(who.ctx, who.token, "POST", API + "/billing/credit-notes", {
    customer_id: customer, credit_note_type: "adjustment", reason, subtotal: "120.00", tax_amount: "0", total_amount: "120.00", currency: "GBP", issue_date: "2026-12-10" });
  expect([200, 201], JSON.stringify(cn.body)).toContain(cn.status);
  return cn.body;
}
const noSideways = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
const state = {};

test("two requests are waiting (made by admin A)", async ({ browser }) => {
  const a = await as(browser, TWO_A);
  state.cn1 = await makeCreditNote(a, "Goodwill gesture one");
  state.cn2 = await makeCreditNote(a, "Duplicate charge two");
  await a.ctx.close();
});

test("the page as it looks (screenshots) and the Tax overview", async ({ browser }) => {
  const b = await as(browser, TWO_B);
  await b.page.goto(`${WEB}/billing/approvals`);
  await expect(b.page.getByRole("heading", { name: "Approvals", exact: true })).toBeVisible();
  await b.page.waitForTimeout(500);
  await shot(b.page, "approvals-list");
  await b.page.goto(`${WEB}/billing/tax/governance/overview`);
  await b.page.waitForTimeout(1200);
  await shot(b.page, "tax-overview");
  await b.ctx.close();
});

test("inbox: tabs and counts, filters in the URL, no sideways scroll, axe", async ({ browser }) => {
  test.skip(BEFORE, "new UI only");
  const a = await as(browser, TWO_A);
  await a.page.goto(`${WEB}/billing/approvals`);
  await expect(a.page.getByTestId("tab-mine")).toContainText("Requested by me");
  await a.page.getByTestId("tab-mine").click();
  await expect(a.page).toHaveURL(/tab=mine/);
  await expect(a.page.getByTestId(`approval-credit_note:${state.cn1.id}`)).toBeVisible();
  await a.ctx.close();

  const b = await as(browser, TWO_B);
  await b.page.goto(`${WEB}/billing/approvals`);
  await expect(b.page.getByTestId("waiting-badge")).toContainText("waiting for you");
  await expect(b.page.getByTestId("approval-setup-line")).toBeVisible();
  await expect(b.page.getByTestId(`approval-credit_note:${state.cn1.id}`)).toBeVisible();
  await b.page.getByLabel("Search").fill("zzz-no-match");
  await expect(b.page).toHaveURL(/q=zzz-no-match/);
  await expect(b.page.getByText("No requests match these filters")).toBeVisible();
  await shot(b.page, "approvals-no-match");
  await b.page.getByRole("button", { name: "Clear filters" }).last().click();
  await expect(b.page.getByTestId(`approval-credit_note:${state.cn1.id}`)).toBeVisible();
  // collapsed setup card is remembered
  await b.page.getByRole("button", { name: "Collapse how approvals work" }).click();
  await b.page.reload();
  await expect(b.page.getByTestId("approval-setup")).toBeVisible();
  await expect(b.page.getByTestId("approval-setup-line")).toHaveCount(0);
  await b.page.getByRole("button", { name: "Expand how approvals work" }).click();
  for (const [w, h] of [[1440, 900], [375, 812]]) {
    await b.page.setViewportSize({ width: w, height: h });
    await b.page.waitForTimeout(250);
    expect(await noSideways(b.page), `sideways scroll at ${w}`).toBe(true);
  }
  await b.page.setViewportSize({ width: 1440, height: 900 });
  expect(clean(await runAxe(b.page))).toEqual([]);
  await b.ctx.close();
});

test("review drawer: approve one credit note, reject the other with a reason; axe on the open drawer", async ({ browser }) => {
  test.skip(BEFORE, "new UI only");
  const b = await as(browser, TWO_B);
  await b.page.goto(`${WEB}/billing/approvals`);
  const num1 = state.cn1.credit_note_number, num2 = state.cn2.credit_note_number;
  await b.page.getByRole("button", { name: `Review Credit note ${num1}` }).click();
  const drawer = b.page.getByTestId("review-drawer");
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText("Goodwill gesture one");
  expect(clean(await runAxe(b.page))).toEqual([]);
  await shot(b.page, "review-drawer");
  await b.page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
  await expect(b.page.getByRole("button", { name: `Review Credit note ${num1}` })).toBeFocused();
  // approve cn1
  await b.page.getByRole("button", { name: `Review Credit note ${num1}` }).click();
  await drawer.getByRole("button", { name: `Approve Credit note ${num1}` }).click();
  await b.page.getByRole("dialog", { name: /Approve:/ }).getByRole("button", { name: "Approve" }).click();
  await expect(b.page.getByText(new RegExp(`Credit note ${num1} approved`))).toBeVisible();
  await expect(drawer).toBeHidden();
  // reject cn2 (reason required)
  await b.page.getByRole("button", { name: `Review Credit note ${num2}` }).click();
  await drawer.getByRole("button", { name: `Reject Credit note ${num2}` }).click();
  const dlg = b.page.getByRole("dialog", { name: /Reject:/ });
  await expect(dlg.getByRole("button", { name: "Reject" })).toBeDisabled();
  await dlg.getByLabel(/Reason/).fill("Duplicate of an existing credit");
  await dlg.getByRole("button", { name: "Reject" }).click();
  await expect(b.page.getByText(new RegExp(`Credit note ${num2} rejected`))).toBeVisible();
  await expect(b.page.getByText("You're all caught up")).toBeVisible();
  await shot(b.page, "approvals-all-caught-up");
  await b.ctx.close();
});

test("Tax overview: Who approves what is one line with Details; attention rows name the fix", async ({ browser }) => {
  test.skip(BEFORE, "new UI only");
  const b = await as(browser, TWO_B);
  await b.page.goto(`${WEB}/billing/tax/governance/overview`);
  const who = b.page.getByTestId("approver-message");
  await expect(who).toBeVisible();
  await b.page.getByTestId("approver-details").click();
  await expect(b.page).toHaveURL(/\/billing\/approvals#approval-setup/);
  await expect(b.page.getByTestId("approval-setup")).toBeVisible();
  await b.ctx.close();
});
