// Finance Approver journeys J1-J8 (16 Dec 2026). LOCAL throw-away backend only (see e2e/README.md). Flags are switched ON
// by the way the backend is started (reset-backend.sh with ROLE_ALIGNMENT_MODES / TENANT_PERIOD_CLOSE /
// APPROVAL_THRESHOLD_MODE in the environment); nothing here changes a default. Synthetic data only.
// Set-up that is not the point of a journey goes through the API; every decision and every FA screen goes through the UI,
// with a screenshot at 1440px and 390px per step in docs/ux/screenshots/fa/.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { api as _api, loginAs, runAxe } from "./helpers.js";

test.describe.configure({ mode: "serial" });

const API = process.env.E2E_API_URL || "http://127.0.0.1:8011";
const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/fa/", import.meta.url));
const ADMIN = "org-admin@zoikolocal.com", BILLING = "billing@zoikolocal.com", FINANCE = "finance@zoikolocal.com";
const notes = [];                                                   // problems found, printed at the end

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
/** Screenshot at desktop and at 390px (the viewport is restored afterwards). */
async function shot(page, name) {
  for (const [w, h, tag] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(250);
    await page.screenshot({ path: `${SHOTS}${name}-${tag}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
async function noOverflow(page, label) {
  for (const w of [1440, 390]) {
    await page.setViewportSize({ width: w, height: 844 });
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (over > 4) notes.push(`${label}: horizontal overflow of ${over}px at ${w}px`);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
const sidebar = (page) => page.locator("aside, nav").first();
let customerId;
async function customer(ctx, token) {
  if (!customerId) {
    const custs = await be(ctx, token, "GET", "/billing/customers?limit=5");
    customerId = (custs.body.items || custs.body.customers || custs.body)[0].id;
  }
  return customerId;
}

test("J1 Org Admin adds a Finance Approver; the Finance Approver sees only their menu", async ({ browser }) => {
  const admin = await as(browser, ADMIN);
  await admin.page.goto("/organization-admin/users");
  await expect(admin.page.getByRole("heading", { name: /User/ }).first()).toBeVisible();
  await shot(admin.page, "J1-1-users");
  await admin.page.getByRole("button", { name: /Invite User/ }).first().click();
  const dlg = admin.page.getByRole("dialog", { name: "Invite User" });
  await expect(dlg.getByText("second pair of eyes")).toBeVisible();                 // role descriptions
  await shot(admin.page, "J1-2-invite-dialog");
  await dlg.getByRole("combobox").first().selectOption("finance_approver").catch(() => {});
  const picker = dlg.getByRole("combobox");
  const options = await picker.first().locator("option").allTextContents();
  expect(options.join("|")).toMatch(/Finance Approver/);
  expect(options.join("|")).not.toMatch(/Super Admin|Org(anization)? Admin/);      // only roles this user may assign
  await admin.ctx.close();

  const fa = await as(browser, FINANCE);
  await fa.page.goto("/billing/approvals");
  await expect(fa.page.getByRole("heading", { name: "Approvals" })).toBeVisible();
  const menu = (await fa.page.locator("aside").first().innerText()).toLowerCase();
  for (const forbidden of ["products", "create invoice", "quotations", "subscriptions", "stripe"]) {
    if (menu.includes(forbidden)) notes.push(`J1: Finance Approver menu shows "${forbidden}"`);
  }
  expect(menu).toContain("approvals");
  await shot(fa.page, "J1-3-fa-approvals-empty");
  const caps = await be(fa.ctx, fa.token, "GET", "/api/v1/me/capabilities");
  expect(caps.status).toBe(200);
  const c = caps.body.capabilities || caps.body;
  expect(c["approvals.decide"]).toBe(true);
  expect(c["billing_document.write"]).toBe(false);
  await fa.ctx.close();
});

test("J2 registration: Org Admin proposes, the FA rejects with a reason, Org Admin resubmits, the FA approves", async ({ browser }) => {
  const admin = await as(browser, ADMIN);
  const regs = await be(admin.ctx, admin.token, "GET", "/api/v1/tax/registrations");
  const ent = await be(admin.ctx, admin.token, "GET", "/api/v1/tax/legal-entities");
  expect(ent.status).toBe(200);
  const entities = ent.body.items || ent.body;
  const juris = await be(admin.ctx, admin.token, "GET", "/api/v1/tax/jurisdictions");
  const types = await be(admin.ctx, admin.token, "GET", "/api/v1/tax/tax-types");
  const gb = (juris.body.items || juris.body).find((j) => j.code === "GB") || (juris.body.items || juris.body)[0];
  const payload = {
    seller_entity_id: entities[0].id, jurisdiction_id: gb.id, tax_type_id: (types.body.items || types.body)[0].id,
    registration_number: `GB${Date.now().toString().slice(-9)}`, valid_from: "2026-01-01",
  };
  const made = await be(admin.ctx, admin.token, "POST", "/api/v1/tax/registrations", payload);
  expect([200, 201], JSON.stringify(made.body)).toContain(made.status);
  const regId = made.body.id;
  expect(made.body.check_state).toBe("pending");

  const fa = await as(browser, FINANCE);
  await fa.page.goto("/billing/approvals");
  await fa.page.getByRole("tab", { name: /Tax registrations/ }).click();
  const card = fa.page.getByTestId(`approval-registration:${regId}`);
  await expect(card.getByText("New tax registration")).toBeVisible();
  await shot(fa.page, "J2-1-fa-sees-registration");
  await card.getByRole("button", { name: /^Reject / }).click();
  const dlg = fa.page.getByRole("dialog");
  await expect(dlg.getByRole("button", { name: "Reject" })).toBeDisabled();           // a reason is required
  await dlg.getByLabel(/Reason/).fill("Number does not match the certificate");
  await shot(fa.page, "J2-2-fa-reject-dialog");
  await dlg.getByRole("button", { name: "Reject" }).click();
  await expect(fa.page.getByRole("dialog")).toBeHidden();
  await expect(fa.page.getByText(/ rejected\.$/).first()).toBeVisible();

  const after = await be(admin.ctx, admin.token, "GET", `/api/v1/tax/registrations`);
  const row = (after.body.items || after.body).find((r) => r.id === regId);
  expect(row.check_state).toBe("rejected");
  expect(row.check_reason).toContain("certificate");                                    // the maker sees the reason
  const notif = await be(admin.ctx, admin.token, "GET", "/api/notifications");
  expect(JSON.stringify(notif.body)).toContain("certificate");                          // ... and is told

  const fixed = await be(admin.ctx, admin.token, "PATCH", `/api/v1/tax/registrations/${regId}`, { notes: "Certificate attached", evidence_ref: "CERT-2026-001" });
  expect([200, 201], JSON.stringify(fixed.body)).toContain(fixed.status);
  await fa.page.reload();
  await fa.page.getByRole("tab", { name: /Tax registrations/ }).click();
  const again = fa.page.getByTestId(`approval-registration:${regId}`);
  await expect(again.getByRole("button", { name: /^Approve / })).toBeVisible();
  await shot(fa.page, "J2-3-fa-sees-resubmission");
  await again.getByRole("button", { name: /^Approve / }).click();
  await expect(fa.page.getByRole("dialog")).toContainText(/effective|Approving/);       // the dialog states the consequence
  await shot(fa.page, "J2-4-fa-approve-dialog");
  await fa.page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(fa.page.getByRole("dialog")).toBeHidden();
  await expect(fa.page.getByText(/ approved\.$/).first()).toBeVisible();
  const done = await be(admin.ctx, admin.token, "GET", `/api/v1/tax/registrations`);
  expect((done.body.items || done.body).find((r) => r.id === regId).check_state).toBe("approved");
  await admin.ctx.close(); await fa.ctx.close();
});

test("J3 credit note: Billing Admin creates, the FA approves", async ({ browser }) => {
  const billing = await as(browser, BILLING);
  await customer(billing.ctx, billing.token);
  const cn = await be(billing.ctx, billing.token, "POST", "/billing/credit-notes", {
    customer_id: customerId, credit_note_type: "adjustment", reason: "Goodwill", subtotal: "400.00", tax_amount: "0", total_amount: "400.00",
    currency: "GBP", issue_date: "2026-12-10" });
  expect([200, 201], JSON.stringify(cn.body)).toContain(cn.status);
  const fa = await as(browser, FINANCE);
  await fa.page.goto("/billing/approvals");
  await fa.page.getByRole("tab", { name: /Credit notes/ }).click();
  await expect(fa.page.getByText(/Credit note /).first()).toBeVisible();
  await shot(fa.page, "J3-1-fa-credit-note");
  await fa.page.getByRole("button", { name: /^Approve Credit note/ }).last().click();
  await shot(fa.page, "J3-2-confirm");
  await fa.page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(fa.page.getByRole("dialog")).toBeHidden();
  await expect(fa.page.getByText(/ approved\.$/).first()).toBeVisible();
  const got = await be(billing.ctx, billing.token, "GET", `/billing/credit-notes/${cn.body.id}`);
  expect(String(got.body.status).toLowerCase()).toMatch(/approved|issued/);
  await billing.ctx.close(); await fa.ctx.close();
});

test("J4 refund: Billing Admin requests, the FA rejects, Billing Admin is told", async ({ browser }) => {
  const billing = await as(browser, BILLING);
  await customer(billing.ctx, billing.token);
  const inv = await be(billing.ctx, billing.token, "GET", `/billing/invoices?customer_id=${customerId}&limit=1`);
  const firstInvoice = (inv.body.items || inv.body.invoices || inv.body)[0];
  const invoiceId = firstInvoice?.id;
  const rf = await be(billing.ctx, billing.token, "POST", "/billing/refunds", {
    customer_id: customerId, refund_type: "manual_refund", refund_source: "invoice", invoice_id: invoiceId, refund_method: "bank_transfer", amount: "75.00", currency: firstInvoice?.currency || "GBP", reason: "Duplicate charge" });
  expect([200, 201], JSON.stringify(rf.body)).toContain(rf.status);
  const sub = await be(billing.ctx, billing.token, "POST", `/billing/refunds/${rf.body.id}/submit`, {});
  expect([200, 201], JSON.stringify(sub.body)).toContain(sub.status);
  const fa = await as(browser, FINANCE);
  await fa.page.goto("/billing/approvals");
  await fa.page.getByRole("tab", { name: /Credit notes, refunds/ }).click();
  await fa.page.getByRole("button", { name: /^Reject Refund/ }).last().click();
  await fa.page.getByRole("dialog").getByLabel(/Reason/).fill("Customer was credited already");
  await shot(fa.page, "J4-1-reject-refund");
  await fa.page.getByRole("dialog").getByRole("button", { name: "Reject" }).click();
  await expect(fa.page.getByRole("dialog")).toBeHidden();
  await expect(fa.page.getByText(/ rejected\.$/).first()).toBeVisible();
  const notif = await be(billing.ctx, billing.token, "GET", "/api/notifications");
  expect(JSON.stringify(notif.body)).toContain("credited already");
  await billing.page.goto("/billing/refunds");
  await shot(billing.page, "J4-2-billing-admin-refunds");
  await billing.ctx.close(); await fa.ctx.close();
});

test("J5 period close: Org Admin asks, the FA approves, a document is redirected and shows the original date, reopen", async ({ browser }) => {
  const admin = await as(browser, ADMIN);
  await admin.page.goto("/billing/finance/period-close");
  await expect(admin.page.getByRole("heading", { name: /Finance controls/ })).toBeVisible();
  await shot(admin.page, "J5-1-finance-controls");
  await admin.page.getByLabel("Month", { exact: true }).fill("2026-11");
  await admin.page.getByRole("button", { name: "Request close" }).click();
  await expect(admin.page.getByText(/waiting|pending/i).first()).toBeVisible();
  await shot(admin.page, "J5-2-close-requested");

  const fa = await as(browser, FINANCE);
  await fa.page.goto("/billing/approvals");
  await fa.page.getByRole("tab", { name: /Period close/ }).click();
  await shot(fa.page, "J5-3-fa-sees-close");
  await fa.page.getByRole("button", { name: /^Approve / }).first().click();
  await fa.page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(fa.page.getByRole("dialog")).toBeHidden();
  await expect(fa.page.getByText(/ approved\.$/).first()).toBeVisible();

  const billing = await as(browser, BILLING);
  await customer(billing.ctx, billing.token);
  const cn = await be(billing.ctx, billing.token, "POST", "/billing/credit-notes", {
    customer_id: customerId, credit_note_type: "adjustment", reason: "Late adjustment", subtotal: "10.00", tax_amount: "0", total_amount: "10.00",
    currency: "GBP", issue_date: "2026-11-05" });
  expect([200, 201], JSON.stringify(cn.body)).toContain(cn.status);
  expect(String(cn.body.issue_date)).toContain("2026-12-01");                            // moved to the next open day
  await billing.page.goto(`/billing/credit-notes/${cn.body.id}`);
  await expect(billing.page.getByTestId("moved-date-note")).toContainText("05 Nov 2026");   // the original date stays visible
  await shot(billing.page, "J5-4-moved-date-note");

  await admin.page.reload();
  await admin.page.getByRole("button", { name: /Ask to reopen/ }).first().click();
  await admin.page.getByLabel(/Why/).fill("Late supplier invoice");
  await admin.page.getByRole("dialog").getByRole("button", { name: "Ask to reopen" }).click();
  await fa.page.goto("/billing/approvals");
  await fa.page.getByRole("tab", { name: /Period close/ }).click();
  await shot(fa.page, "J5-5-fa-sees-reopen");
  await fa.page.getByRole("button", { name: /^Approve / }).first().click();
  await fa.page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(fa.page.getByRole("dialog")).toBeHidden();
  await expect(fa.page.getByText(/ approved\.$/).first()).toBeVisible();
  await admin.ctx.close(); await fa.ctx.close(); await billing.ctx.close();
});

test("J6 approval limit: Org Admin proposes, the FA approves, a small credit note needs no approval, a large one does", async ({ browser }) => {
  const admin = await as(browser, ADMIN);
  await admin.page.goto("/billing/finance/period-close");
  await admin.page.getByRole("tab", { name: "Approval limits" }).click();
  await admin.page.getByLabel("Currency").fill("GBP");
  await admin.page.getByLabel(/Amount/).fill("100");
  await admin.page.getByRole("button", { name: "Propose limit" }).click();
  await shot(admin.page, "J6-1-limit-proposed");
  const fa = await as(browser, FINANCE);
  await fa.page.goto("/billing/approvals");
  await fa.page.getByRole("tab", { name: /Period close & limits/ }).click();
  await shot(fa.page, "J6-2-fa-sees-limit");
  await fa.page.getByRole("button", { name: /^Approve / }).first().click();
  await fa.page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(fa.page.getByRole("dialog")).toBeHidden();
  await expect(fa.page.getByText(/ approved\.$/).first()).toBeVisible();
  const billing = await as(browser, BILLING);
  await customer(billing.ctx, billing.token);
  const mk = (amount) => be(billing.ctx, billing.token, "POST", "/billing/credit-notes", {
    customer_id: customerId, credit_note_type: "adjustment", reason: "Limit test", subtotal: amount, tax_amount: "0", total_amount: amount,
    currency: "GBP", issue_date: "2026-12-12" });
  const small = await mk("20.00"), large = await mk("500.00");
  expect(String(small.body.status).toLowerCase()).toMatch(/approved/);                    // below the limit: no approval needed
  expect(String(large.body.status).toLowerCase()).toMatch(/draft/);                       // above it: waits for the FA
  await admin.ctx.close(); await fa.ctx.close(); await billing.ctx.close();
});

test("J7 the Finance Approver is refused anything outside their role, by URL and through the assistant", async ({ browser }) => {
  const fa = await as(browser, FINANCE);
  for (const url of ["/billing/invoices/create", "/billing/products", "/organization-admin/users", "/organization-admin/dashboard"]) {
    await fa.page.goto(url);
    await fa.page.waitForLoadState("networkidle");
    const path = new URL(fa.page.url()).pathname;
    const body = (await fa.page.locator("body").innerText()).toLowerCase();
    if (path === url) notes.push(`J7: ${url} opened for a Finance Approver`);
    else if (!body.includes("you don't have access")) notes.push(`J7: ${url} redirected without the no-access notice`);
    if (url === "/billing/invoices/create") await shot(fa.page, "J7-1-forbidden-url");
  }
  await customer(fa.ctx, fa.token).catch(() => {});
  const draft = await be(fa.ctx, fa.token, "POST", "/api/chatbot/actions/draft", { action_type: "invoice_draft", proposed_params: { customer_id: customerId } });
  expect(draft.status).toBe(403);                                                         // the assistant uses the same role check
  const settings = await be(fa.ctx, fa.token, "PUT", "/api/organizations/me", { organization_name: "x" });
  expect([403, 404, 405]).toContain(settings.status);
  await fa.ctx.close();
});

test("J8 the last Org Admin cannot be demoted", async ({ browser }) => {
  const admin = await as(browser, ADMIN);
  const res = await be(admin.ctx, admin.token, "PUT", `/api/auth/admin/users/${admin.user.id}`, { role: "billing_admin" });
  expect(res.status).toBe(403);
  expect(JSON.stringify(res.body)).toMatch(/last|only/i);
  await admin.page.goto("/organization-admin/users");
  await shot(admin.page, "J8-1-users");
  await admin.ctx.close();
});

test("axe on the Finance Approver screens", async ({ browser }) => {
  const fa = await as(browser, FINANCE);
  for (const [url, name] of [["/billing/approvals", "approvals"], ["/billing/finance/period-close", "finance-controls"]]) {
    await fa.page.goto(url);
    await fa.page.waitForLoadState("networkidle");
    const v = await runAxe(fa.page);
    for (const x of v) notes.push(`axe ${name}: [${x.impact}] ${x.id} (${x.count}) ${x.help}`);
    await noOverflow(fa.page, name);
  }
  await fa.ctx.close();
});

test.afterAll(() => {
  console.log("\nPROBLEMS FOUND:\n" + (notes.length ? notes.map((n) => `  - ${n}`).join("\n") : "  none"));
});
