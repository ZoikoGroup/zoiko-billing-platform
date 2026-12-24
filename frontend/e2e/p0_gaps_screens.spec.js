// tax/p0-gaps follow-ups (24 Dec 2026): screenshots of the changed screens. LOCAL throw-away backend only (see README.md;
// reset-backend.sh seeds the orgs and staff). Shots at 1440 and 390 go to docs/ux/screenshots/p0-gaps-followups/.
//  - Bell / Notifications: an approval waiting for the viewer (a pending platform-role change by another administrator).
//  - Approvals inbox: Customer column, "Decided" tab with who / when / reason.
//  - Tax overview: Held invoices card; "A Finance Approver decides credit notes, refunds, ..." wording.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs, runAxe } from "./helpers.js";

test.describe.configure({ mode: "serial" });
const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/p0-gaps-followups/", import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const API = process.env.E2E_API_URL || "http://127.0.0.1:8011";
const PA = "platform-admin@zoikolocal.com", PB = "platform-admin-b@zoikolocal.com", TARGET = "auditor@zoikolocal.com";
const TWO_A = "admin-a@fb2.example.com", TWO_B = "admin-b@fb2.example.com", WITH_FA = "org-admin@zoikolocal.com";
const serious = async (page) => (await runAxe(page)).filter((v) => v.impact === "serious" || v.impact === "critical");

async function shot(page, name) {
  for (const [w, h, t] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${SHOTS}${name}-${t}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
async function backend(ctx, token, method, path, data) {   // straight to the local backend (set-up only)
  const res = await ctx.request.fetch(API + path, { method, data, headers: { authorization: `Bearer ${token}` } });
  return { status: res.status(), body: await res.json().catch(() => null) };
}
async function as(browser, email) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const session = await loginAs(ctx, email);
  return { ctx, page: await ctx.newPage(), token: session.access_token };
}

test("Notifications: a pending role change by another administrator is an approval waiting for you", async ({ browser }) => {
  const a = await as(browser, PA);
  await a.page.goto(`${WEB}/super-admin/platform-roles`);
  const pending = a.page.locator("tr[data-role-row]", { hasText: TARGET }).getByTestId("pending-approval");
  await expect(a.page.locator("tr[data-role-row]", { hasText: TARGET })).toBeVisible();
  if (!(await pending.count())) {                       // a rerun on the same database: the change is already waiting
    await a.page.getByRole("button", { name: `Change platform role for ${TARGET}` }).click();
    const editor = a.page.getByRole("region", { name: `Platform roles for ${TARGET}` });
    await editor.getByRole("checkbox", { name: /^Security Operator/ }).check();
    await editor.getByRole("button", { name: "Save platform roles" }).click();
    await expect(a.page.getByTestId("roles-toast")).toContainText("Change sent for approval");
  }
  await a.ctx.close();

  const b = await as(browser, PB);
  await b.page.goto(`${WEB}/super-admin/notifications`);
  await expect(b.page.getByText(/Approval waiting for you/).first()).toBeVisible();
  const v = await serious(b.page);
  expect(v.map((x) => `${x.id}: ${x.nodes.map((n) => JSON.stringify(n.target ?? n)).join(" | ")}`)).toEqual([]);
  await shot(b.page, "notifications-approval-waiting");
  await b.ctx.close();
});

test("Approvals: Customer column, then the Decided tab with who, when and why", async ({ browser }) => {
  const a = await as(browser, TWO_A);
  const custs = await backend(a.ctx, a.token, "GET", "/billing/customers?limit=5");
  const customer = (custs.body.items || custs.body.customers || custs.body)[0].id;
  const made = [];
  for (const reason of ["Goodwill gesture", "Duplicate charge"]) {
    const cn = await backend(a.ctx, a.token, "POST", "/billing/credit-notes", {
      customer_id: customer, credit_note_type: "adjustment", reason, subtotal: "120.00", tax_amount: "0", total_amount: "120.00", currency: "GBP", issue_date: "2026-12-10" });
    expect([200, 201], JSON.stringify(cn.body)).toContain(cn.status);
    made.push(cn.body);
  }
  await a.ctx.close();

  const b = await as(browser, TWO_B);
  await b.page.goto(`${WEB}/billing/approvals`);
  await expect(b.page.getByRole("heading", { name: "Approvals", exact: true })).toBeVisible();
  await expect(b.page.getByRole("columnheader", { name: "Customer" })).toBeVisible();
  await b.page.waitForTimeout(400);
  await shot(b.page, "approvals-customer-column");

  const num = made[1].credit_note_number;
  await b.page.getByRole("button", { name: `Review Credit note ${num}` }).click();
  await b.page.getByTestId("review-drawer").getByRole("button", { name: `Reject Credit note ${num}` }).click();
  const dlg = b.page.getByRole("dialog", { name: /Reject:/ });
  await dlg.getByLabel(/Reason/).fill("Duplicate of an existing credit");
  await dlg.getByRole("button", { name: "Reject" }).click();
  await expect(b.page.getByText(new RegExp(`Credit note ${num} rejected`))).toBeVisible();

  await b.page.getByRole("tab", { name: /Decided/ }).click();
  await expect(b.page.getByText("Duplicate of an existing credit").first()).toBeVisible();
  expect(await serious(b.page)).toEqual([]);
  await shot(b.page, "approvals-decided-tab");
  await b.ctx.close();
});

test("Tax overview: Held invoices card and the Finance Approver wording", async ({ browser }) => {
  const o = await as(browser, WITH_FA);
  await o.page.goto(`${WEB}/billing/tax/governance/overview`);
  await expect(o.page.getByTestId("kpi-held")).toBeVisible();
  await expect(o.page.getByTestId("kpi-held")).toContainText("Held invoices");
  await expect(o.page.getByTestId("approver-message"))
    .toContainText("A Finance Approver decides credit notes, refunds, write-offs, debit notes and tax adjustments.");
  // A regime change is waiting in the seed: the amber notice says governed tax is on, and no second line repeats it.
  const notice = o.page.locator("[data-testid^='pending-']").first();
  if (await notice.count()) {
    await expect(o.page.getByText("Governed tax is on for this company.")).toHaveCount(0);
  }
  await o.page.waitForTimeout(600);
  expect(await serious(o.page)).toEqual([]);
  await shot(o.page, "tax-overview-held-invoices");
  await o.ctx.close();
});
