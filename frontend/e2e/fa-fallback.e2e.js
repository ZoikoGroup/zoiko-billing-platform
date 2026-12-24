// No-Finance-Approver journeys F1-F3 (16 Dec 2026, decisions 1 and 2). LOCAL throw-away backend only; the three synthetic
// organizations come from fa_fallback_fixture.py (run by reset-backend.sh). Flags are ON by the way the backend is started.
// Screenshots at 1440px and 390px in docs/ux/screenshots/fa/.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { approvalRow, approvalsUrl, confirmDialog, loginAs, openLearnMore, openReview, runAxe } from "./helpers.js";

test.describe.configure({ mode: "serial" });

const API = process.env.E2E_API_URL || "http://127.0.0.1:8011";
const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/fa/", import.meta.url));
const notes = [];

async function be(ctx, token, method, path, data) {
  const res = await ctx.request.fetch(`${API}${path}`, { method, data, headers: { authorization: `Bearer ${token}` } });
  return { status: res.status(), body: await res.json().catch(() => null) };
}
async function as(browser, email) {
  const ctx = await browser.newContext();
  const session = await loginAs(ctx, email);
  const page = await ctx.newPage();
  page.on("pageerror", (e) => notes.push(`${email}: page error ${e.message}`));
  return { ctx, page, token: session.access_token, user: session.user };
}
async function shot(page, name) {
  for (const [w, h, tag] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(250);
    await page.screenshot({ path: `${SHOTS}${name}-${tag}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
async function customerOf(who) {
  const custs = await be(who.ctx, who.token, "GET", "/billing/customers?limit=5");
  return (custs.body.items || custs.body.customers || custs.body)[0].id;
}
async function makeCreditNote(who, reason) {
  const cn = await be(who.ctx, who.token, "POST", "/billing/credit-notes", {
    customer_id: await customerOf(who), credit_note_type: "adjustment", reason, subtotal: "120.00", tax_amount: "0",
    total_amount: "120.00", currency: "GBP", issue_date: "2026-12-10" });
  expect([200, 201], JSON.stringify(cn.body)).toContain(cn.status);
  return cn.body;
}
// The inbox lists requests in a table; Approve / Reject live in the review drawer of a row (opened here).
async function approveButton(page, number) {
  const drawer = await openReview(page, approvalRow(page, number));
  return drawer.getByRole("button", { name: `Approve Credit note ${number}` });
}

test("F1 two Org Admins, no Finance Approver: one creates a credit note, the other approves", async ({ browser }) => {
  const a = await as(browser, "admin-a@fb2.example.com");
  const cn = await makeCreditNote(a, "Goodwill (fallback F1)");
  await a.page.goto(approvalsUrl("credit"));
  await expect(await openLearnMore(a.page)).toContainText("no Finance Approver");                     // the card suggests adding one
  await expect(approvalRow(a.page, cn.credit_note_number)).toBeVisible();
  await expect(await approveButton(a.page, cn.credit_note_number)).toBeDisabled();                    // the maker cannot decide it
  await expect(a.page.getByText(/another Org Admin must decide it/)).toBeVisible();
  await shot(a.page, "F1-1-maker-cannot-decide");
  const refused = await be(a.ctx, a.token, "POST", `/api/v1/approvals/credit_note/${cn.id}/approve`, {});
  expect(refused.status).toBe(403);                                                                   // and the server agrees
  await a.ctx.close();

  const b = await as(browser, "admin-b@fb2.example.com");
  await b.page.goto(approvalsUrl("credit"));
  await expect(await openLearnMore(b.page)).toBeVisible();
  const bApprove = await approveButton(b.page, cn.credit_note_number);
  await expect(bApprove).toBeEnabled();
  await bApprove.click();
  await expect(b.page.getByTestId("self-approval-question")).toHaveCount(0);                          // a different person: no confirmation
  await shot(b.page, "F1-2-other-admin-confirm");
  await confirmDialog(b.page).getByRole("button", { name: "Approve" }).click();
  await expect(confirmDialog(b.page)).toBeHidden();
  await expect(b.page.getByText(/ approved\.$/).first()).toBeVisible();
  const got = await be(b.ctx, b.token, "GET", `/billing/credit-notes/${cn.id}`);
  expect(String(got.body.status).toLowerCase()).toMatch(/approved|issued/);
  const audit = await be(b.ctx, b.token, "GET", `/billing/audit-logs?entity_type=CreditNote&entity_id=${cn.id}`);
  expect(JSON.stringify(audit.body)).not.toContain("SINGLE_USER_SELF_APPROVED");                      // not a self-approval
  await b.ctx.close();
});

test("F2 sole Org Admin: confirms, approves their own entry, the audit shows SINGLE_USER_SELF_APPROVED", async ({ browser }) => {
  const solo = await as(browser, "solo@fb1.example.com");
  const cn = await makeCreditNote(solo, "Correction (fallback F2)");
  const direct = await be(solo.ctx, solo.token, "POST", `/api/v1/approvals/credit_note/${cn.id}/approve`, {});
  expect(direct.status).toBe(409);                                                                    // refused without the confirmation
  expect(JSON.stringify(direct.body)).toContain("You are the only admin. Approve your own entry?");
  await solo.page.goto(approvalsUrl("credit"));
  await expect(await openLearnMore(solo.page)).toContainText("Add a Finance Approver");
  await shot(solo.page, "F2-1-sole-admin-approvals");
  await (await approveButton(solo.page, cn.credit_note_number)).click();
  const dlg = confirmDialog(solo.page);
  await expect(dlg.getByTestId("self-approval-question")).toHaveText("You are the only admin. Approve your own entry?");
  await shot(solo.page, "F2-2-confirmation-dialog");
  await dlg.getByRole("button", { name: "Yes, approve my own entry" }).click();
  await expect(confirmDialog(solo.page)).toBeHidden();
  await expect(solo.page.getByText(/ approved\.$/).first()).toBeVisible();
  const audit = await be(solo.ctx, solo.token, "GET", `/billing/audit-logs?entity_type=CreditNote&entity_id=${cn.id}`);
  expect(audit.status, JSON.stringify(audit.body)).toBe(200);
  expect(JSON.stringify(audit.body)).toContain("SINGLE_USER_SELF_APPROVED");
  await solo.ctx.close();
});

test("F3 last Finance Approver demoted with items pending: the Org Admin is told and can decide them", async ({ browser }) => {
  const billing = await as(browser, "billing@fb3.example.com");
  const cn = await makeCreditNote(billing, "Goodwill (fallback F3)");
  const admin = await as(browser, "admin@fb3.example.com");
  await admin.page.goto(approvalsUrl("credit"));                                                      // with a Finance Approver: view only
  await expect(await approveButton(admin.page, cn.credit_note_number)).toBeDisabled();
  await expect(admin.page.getByRole("link", { name: "Add a Finance Approver" })).toHaveCount(0);
  await admin.page.goto("/organization-admin/users");
  await admin.page.getByPlaceholder("Search by name or email...").fill("finance@fb3");
  await admin.page.getByRole("button", { name: "Edit user" }).first().click();
  const edit = admin.page.getByRole("dialog", { name: "Edit User" });
  await edit.getByRole("combobox").first().selectOption("billing_admin");
  await shot(admin.page, "F3-1-demote-the-last-finance-approver");
  await edit.getByRole("button", { name: "Save Changes" }).click();
  await expect(edit).toBeHidden();
  const notif = await be(admin.ctx, admin.token, "GET", "/api/notifications");
  expect(JSON.stringify(notif.body)).toContain("Your last Finance Approver was removed");              // the notice
  await admin.page.goto(approvalsUrl("credit"));
  await expect(await openLearnMore(admin.page)).toBeVisible();
  const decide = await approveButton(admin.page, cn.credit_note_number);
  await expect(decide).toBeEnabled();                                                                 // now decidable by the Org Admin
  await shot(admin.page, "F3-2-org-admin-can-decide");
  await decide.click();
  await confirmDialog(admin.page).getByRole("button", { name: "Approve" }).click();
  await expect(confirmDialog(admin.page)).toBeHidden();
  await expect(admin.page.getByText(/ approved\.$/).first()).toBeVisible();
  await admin.ctx.close(); await billing.ctx.close();
});

test("F4 Zoiko's tenant tax approver sees each registration and who approved it", async ({ browser }) => {
  const tta = await as(browser, "tenant-tax-approver@zoikolocal.com");
  await tta.page.goto("/super-admin/tax-approvals");
  const regs = tta.page.getByTestId("activation-registrations").first();
  await expect(regs).toBeVisible();
  await expect(regs).toContainText("Approved by:");
  await shot(tta.page, "F4-1-activation-review-registrations");
  await tta.ctx.close();
});

test("axe on the fallback screens", async ({ browser }) => {
  const solo = await as(browser, "solo@fb1.example.com");
  await makeCreditNote(solo, "Axe (fallback)");
  await solo.page.goto("/billing/approvals");
  await expect(solo.page.getByTestId("approval-setup")).toBeVisible();
  await solo.page.waitForTimeout(800);
  const v = await runAxe(solo.page);
  for (const x of v) notes.push(`axe fallback approvals: [${x.impact}] ${x.id} (${x.count}) ${x.help}`);
  await solo.ctx.close();
});

test.afterAll(() => {
  console.log("\nFALLBACK PROBLEMS FOUND:\n" + (notes.length ? notes.map((n) => `  - ${n}`).join("\n") : "  none"));
});
