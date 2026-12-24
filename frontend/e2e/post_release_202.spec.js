// Post-release checks of PR #202 (22 Dec 2026). LOCAL throw-away backend only (see e2e/README.md): the synthetic seed plus
// post_release_fixture.py. Set-up goes through the API; every check itself goes through the UI where there is one.
// Screenshots at 1440px and 390px in docs/ux/screenshots/release-202/. Results are written to test-results/e2e/pr202-results.json.
import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { approvalRow, approvalsUrl, confirmDialog, loginAs, openLearnMore, openReview, runAxe, totp, PASSWORD } from "./helpers.js";

test.describe.configure({ mode: "serial" });

const API = process.env.E2E_API_URL || "http://127.0.0.1:8011";
const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/release-202/", import.meta.url));
const OUT = fileURLToPath(new URL("../test-results/e2e/pr202/", import.meta.url));
const RESULTS = fileURLToPath(new URL("../test-results/e2e/pr202-results.json", import.meta.url));
const PY = process.env.E2E_PYTHON || fileURLToPath(new URL("../../backend/.venv/Scripts/python.exe", import.meta.url));
const INVITE_LOG = process.env.E2E_INVITE_LOG || "C:/Temp/pr202.sqlite3.invites.log";
mkdirSync(SHOTS, { recursive: true });
mkdirSync(OUT, { recursive: true });

const notes = [];
const results = {};                                            // check id -> { status, shots, note }
const shots = [];
const SOLE = "solo@fb1.example.com", TWO_A = "admin-a@fb2.example.com", TWO_B = "admin-b@fb2.example.com";
const WITH_FA = "org-admin@zoikolocal.com", IN_ADMIN = "admin@pr202-in.example.com", US_ADMIN = "admin@pr202-us.example.com";
const A = "platform-admin@zoikolocal.com", B = "platform-admin-b@zoikolocal.com";
const SOLE_MSG = "You're the only admin: you approve your own credit notes";
const ORGADMINS_MSG = "another Org Admin (never the requester) approves your credit notes";

async function be(ctx, token, method, path, data) {
  const res = await ctx.request.fetch(`${API}${path}`, { method, data, headers: { authorization: `Bearer ${token}` } });
  return { status: res.status(), body: await res.json().catch(() => null), res };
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
    await page.screenshot({ path: `${SHOTS}${name}-${tag}.png`, fullPage: false });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  shots.push(`docs/ux/screenshots/release-202/${name}-1440.png`);
}
async function enrolMfa(who) {
  const start = await be(who.ctx, who.token, "POST", "/api/auth/mfa/setup/start");
  expect(start.status).toBe(200);
  const verify = await be(who.ctx, who.token, "POST", "/api/auth/mfa/setup/verify", { code: totp(start.body.secret) });
  expect(verify.status).toBe(200);
  return start.body.secret;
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
async function ensureMeter(who) {
  const list = await be(who.ctx, who.token, "GET", "/billing/products?limit=50");
  const items = list.body?.items || list.body?.products || (Array.isArray(list.body) ? list.body : []);
  const found = items.find((p) => p.name === "PR202 Consulting hours");
  if (found) return found;
  const made = await be(who.ctx, who.token, "POST", "/billing/products", {
    name: "PR202 Consulting hours", code: "PR202-HRS", product_type: "usage", billing_frequency: "usage_based", unit_label: "hour",
    default_price: 40, currency: "GBP", is_usage_billable: true, is_subscribable: false, is_active: true });
  expect([200, 201], JSON.stringify(made.body)).toContain(made.status);
  return made.body;
}
// The inbox lists requests in a table; Approve lives in the review drawer of a row (opened here).
async function approveButton(page, number) {
  const drawer = await openReview(page, approvalRow(page, number));
  return drawer.getByRole("button", { name: `Approve Credit note ${number}` });
}
const state = { email: `nia.${Date.now().toString(36)}b@zoikogroup.com` };                                              // shared between serial tests (secrets of the synthetic users)

test.beforeEach(() => { shots.length = 0; });
test.afterEach(async ({}, testInfo) => {
  const id = testInfo.title.split(" ")[0];
  results[id] = { title: testInfo.title, status: testInfo.status === "passed" ? "PASS" : "FAIL", shots: [...shots], error: testInfo.error?.message?.split("\n")[0] };
  writeFileSync(RESULTS, JSON.stringify({ results, notes }, null, 2));
});

// ───────────────────────────── STAFF INVITES ─────────────────────────────
test("SI1 Admin A requests an invite; A cannot approve it; Admin B approves with MFA; invitee sets a password and is held on MFA setup", async ({ browser }) => {
  const a = await as(browser, A);
  await a.page.goto("/super-admin/zoiko-staff");
  await expect(a.page.getByRole("heading", { name: "Zoiko staff" })).toBeVisible();
  await a.page.getByRole("button", { name: "Invite staff" }).click();                          // the invite form is a side panel (24 Dec 2026)
  const form = a.page.getByRole("dialog", { name: "Invite staff" });
  await form.getByLabel("First name").fill("Nia");
  await form.getByLabel("Last name").fill("Newhire");
  await form.getByLabel("Company email").fill(state.email);
  await form.getByRole("checkbox", { name: /Auditor/ }).check();
  await form.getByLabel(/Reason/).fill("New auditor joining the compliance team");
  await shot(a.page, "SI1-1-request-form");
  await form.getByRole("button", { name: "Request invitation" }).click();
  await expect(a.page.getByText("Invitation requested.")).toBeVisible();
  const row = a.page.locator("[data-invite-row]").filter({ hasText: state.email });
  await expect(row).toContainText(/waiting for approval/i);
  await expect(row.getByRole("button", { name: /^Approve invitation for/ })).toHaveCount(0);  // the maker has no approve button
  await shot(a.page, "SI1-2-pending-own-request");
  const list = await be(a.ctx, a.token, "GET", "/api/super-admin/staff-invites");
  const invite = list.body.invites.find((i) => i.email === state.email);
  const own = await be(a.ctx, a.token, "POST", `/api/super-admin/staff-invites/${invite.id}/approve`, {});
  expect(own.status, JSON.stringify(own.body)).toBe(403);                                      // and the server agrees
  expect(JSON.stringify(own.body)).toContain("cannot approve your own");
  await a.ctx.close();

  const b = await as(browser, B);
  state.bSecret = await enrolMfa(b);
  await b.page.goto("/super-admin/zoiko-staff");
  await b.page.getByRole("button", { name: `Approve invitation for ${state.email}` }).click();
  const prompt = b.page.getByRole("dialog", { name: "Confirm with MFA" });
  await expect(prompt).toBeVisible();
  await shot(b.page, "SI1-3-b-mfa-prompt");
  await prompt.getByLabel("Authenticator code").fill(totp(state.bSecret, 1));                 // the enrolment code was just used
  await prompt.getByRole("button", { name: "Confirm" }).click();
  await expect(b.page.getByRole("status").filter({ hasText: /^Approved/ })).toBeVisible();
  await shot(b.page, "SI1-4-approved");
  await b.ctx.close();

  // the "email": SMTP is not configured locally, so the launcher writes each invitation link to a local file
  expect(existsSync(INVITE_LOG), "invite link log").toBe(true);
  const line = readFileSync(INVITE_LOG, "utf8").trim().split("\n").filter((l) => l.startsWith(state.email)).pop();
  expect(line, "an invitation link was created for the invitee").toBeTruthy();
  const link = new URL(line.split("\t")[1]);

  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  await page.goto(`/auth/accept-invite${link.search}`);
  await page.getByPlaceholder("Create a strong password").fill("Nia-Newhire#2026x");
  await page.getByPlaceholder("Confirm your password").fill("Nia-Newhire#2026x");
  await shot(page, "SI1-5-invitee-sets-password");
  await page.locator("button[type=submit]").click();
  await expect(page.getByRole("heading", { name: "Account created successfully" })).toBeVisible();
  await shot(page, "SI1-5b-password-set");

  const login = await ctx.request.post(`${API}/api/auth/staff/login`, { data: { email: state.email, password: "Nia-Newhire#2026x" } });
  expect(login.status()).toBe(200);
  const session = await login.json();
  expect(session.user.is_verified).toBe(false);
  state.invitee = session;
  await ctx.addInitScript(([x, r, u]) => {
    if (localStorage.getItem("zoiko_billing_access")) return;                       // keep what the app stored after MFA enrolment
    localStorage.setItem("zoiko_billing_access", x); localStorage.setItem("zoiko_billing_refresh", r); localStorage.setItem("zoiko_billing_user", JSON.stringify(u));
  }, [session.access_token, session.refresh_token, session.user]);
  for (const path of ["/super-admin/zoiko-staff", "/super-admin/tax-compliance", "/super-admin/platform-roles"]) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/auth\/mfa-required/);                                      // every super-admin page redirects
  }
  await expect(page.getByRole("heading", { name: "Set up your authenticator" })).toBeVisible();
  await shot(page, "SI1-6-held-on-mfa-setup");
  const api403 = await ctx.request.fetch(`${API}/api/super-admin/staff-invites`, { headers: { authorization: `Bearer ${session.access_token}` } });
  expect(api403.status()).toBe(403);                                                           // the server holds the account too

  await page.getByRole("button", { name: "Start setup" }).click();
  const secret = (await page.locator("code").first().innerText()).trim();
  await page.getByLabel("Code from the app").fill(totp(secret));
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByRole("list", { name: "Recovery codes" })).toBeVisible();
  await shot(page, "SI1-7-enrolled-recovery-codes");
  await page.getByRole("button", { name: /saved them, continue/ }).click();
  await page.goto("/super-admin/tax-compliance");
  await expect(page).toHaveURL(/\/super-admin\/tax-compliance/);
  await expect(page.getByText(/Compliance/i).first()).toBeVisible();
  await shot(page, "SI1-8-super-admin-page-after-mfa");
  await ctx.close();
});

test("SI2 a disallowed email domain and conflicting roles are refused with a plain message", async ({ browser }) => {
  const a = await as(browser, A);
  await a.page.goto("/super-admin/zoiko-staff");
  await a.page.getByRole("button", { name: "Invite staff" }).click();
  const form = a.page.getByRole("dialog", { name: "Invite staff" });
  await form.getByLabel("First name").fill("Eve");
  await form.getByLabel("Last name").fill("Outsider");
  await form.getByLabel("Company email").fill("eve.outsider@gmail.com");
  await form.getByRole("checkbox", { name: /Auditor/ }).check();
  await form.getByLabel(/Reason/).fill("Testing the domain rule here");
  await form.getByRole("button", { name: "Request invitation" }).click();
  await expect(form.getByRole("alert").filter({ hasText: /company email address/i })).toBeVisible();   // the server's refusal
  await shot(a.page, "SI2-1-domain-refused");
  await form.getByLabel("Company email").fill("eve.ok@zoikogroup.com");
  await form.getByRole("checkbox", { name: /Auditor/ }).uncheck();
  await form.getByRole("checkbox", { name: /Tax reviewer/i }).check();
  await form.getByRole("checkbox", { name: /Tax publisher/i }).check();
  const alert = form.getByTestId("role-conflict");
  await expect(alert).toBeVisible();
  await expect(form.getByRole("button", { name: "Request invitation" })).toBeDisabled();
  await shot(a.page, "SI2-2-role-conflict");
  const api = await be(a.ctx, a.token, "POST", "/api/super-admin/staff-invites", {
    first_name: "Eve", last_name: "Ok", email: "eve.ok@zoikogroup.com", roles: ["tax_reviewer", "tax_publisher"], reason: "Conflict check via API" });
  expect(api.status).toBeGreaterThanOrEqual(400);
  expect(api.status).toBeLessThan(500);
  await a.ctx.close();
});

test("SI3 an existing super admin without MFA is not blocked: banner and MFA setup reachable", async ({ browser }) => {
  const legacy = await as(browser, "legacy-admin@zoikolocal.com");
  expect(legacy.user.is_verified).toBe(false);
  expect(legacy.user.mfa_enrolment_required).not.toBe(true);
  await legacy.page.goto("/super-admin/tax-compliance");
  await expect(legacy.page).toHaveURL(/\/super-admin\/tax-compliance/);
  await expect(legacy.page.getByTestId("mfa-prompt")).toContainText("Set up MFA now");
  await shot(legacy.page, "SI3-1-banner-not-blocked");
  await legacy.page.getByRole("link", { name: "Set up MFA now" }).click();
  await expect(legacy.page.getByRole("heading", { name: "Set up your authenticator" })).toBeVisible();
  await legacy.page.getByRole("button", { name: "Start setup" }).click();
  await expect(legacy.page.locator("code").first()).toBeVisible();
  await shot(legacy.page, "SI3-2-mfa-setup-open");
  const me = await be(legacy.ctx, legacy.token, "GET", "/api/auth/me");
  expect(me.status).toBe(200);
  await legacy.ctx.close();
});

test("SI4 deactivate with a reason; the last-holder guard refuses; a deactivated user cannot sign in", async ({ browser }) => {
  const a = await as(browser, A);
  await a.page.goto("/super-admin/zoiko-staff");
  // last-holder guard: the only Tenant Tax Approver while tenant proposals are pending
  // Deactivate is in the row's menu and asks for a reason in a dialog (24 Dec 2026); a server refusal stays in the dialog.
  await a.page.getByRole("button", { name: "Actions for tenant-tax-approver@zoikolocal.com" }).click();
  await a.page.getByRole("menuitem", { name: "Deactivate" }).click();
  const refuse = a.page.getByRole("dialog", { name: /^Deactivate / });
  await refuse.getByLabel(/Reason/).fill("Trying to remove the only tax approver");
  await refuse.getByRole("button", { name: "Deactivate account" }).click();
  await expect(refuse.getByText(/This is the last active tenant tax approver/)).toBeVisible();
  const still = await as(browser, "tenant-tax-approver@zoikolocal.com");
  expect(still.user.is_active).not.toBe(false);                                                // still able to sign in
  await still.ctx.close();
  await shot(a.page, "SI4-1-last-holder-refused");
  await refuse.getByRole("button", { name: "Cancel" }).click();

  await a.page.getByRole("button", { name: `Actions for ${state.email}` }).click();
  await a.page.getByRole("menuitem", { name: "Deactivate" }).click();
  const confirm = a.page.getByRole("dialog", { name: /^Deactivate / });
  await confirm.getByLabel(/Reason/).fill("Left the company: access removed");
  await confirm.getByRole("button", { name: "Deactivate account" }).click();
  await expect(a.page.getByText("Account deactivated.")).toBeVisible();
  const gone = a.page.getByTestId("deactivated-staff");
  await gone.locator("summary").click();
  const row = gone.getByRole("row").filter({ hasText: state.email });
  await expect(row).toContainText("Deactivated");
  await shot(a.page, "SI4-2-deactivated");
  const login = await a.ctx.request.post(`${API}/api/auth/staff/login`, { data: { email: state.email, password: "Nia-Newhire#2026x" } });
  expect([400, 401, 403]).toContain(login.status());
  await a.ctx.close();
});

// ───────────────────────────── APPROVAL MESSAGES ─────────────────────────────
test("AM1 sole Org Admin: User Management and Approvals show the same single message; Approvals one banner", async ({ browser }) => {
  const solo = await as(browser, SOLE);
  await solo.page.goto("/organization-admin/users");
  const warn = solo.page.getByTestId("no-finance-approver-warning");
  await expect(warn).toContainText(SOLE_MSG);
  const usersText = (await warn.innerText()).replace(/\s+/g, " ").trim();
  await shot(solo.page, "AM1-1-user-management-sole-admin");
  await solo.page.goto("/billing/approvals");
  const banner = await openLearnMore(solo.page);
  await expect(banner).toHaveCount(1);
  const approvalsText = (await banner.innerText()).replace(/\s+/g, " ").trim();
  expect(approvalsText.startsWith(usersText.slice(0, 200)), `same message:\n${usersText}\n${approvalsText}`).toBe(true);
  await expect(solo.page.getByTestId("fallback-banner").getByText(SOLE_MSG)).toHaveCount(1);   // one banner only (the short line above it is the first sentence of the same message)
  await expect(solo.page.getByText("Add a Finance Approver").or(solo.page.getByText("no Finance Approver"))).not.toHaveCount(0);
  await shot(solo.page, "AM1-2-approvals-sole-admin");
  await solo.ctx.close();
});

test("AM2 two Org Admins, no FA: another Org Admin approves; the creator cannot", async ({ browser }) => {
  const a = await as(browser, TWO_A);
  const cn = await makeCreditNote(a, "Goodwill (post-release 202)");
  await a.page.goto("/organization-admin/users");
  await expect(a.page.getByTestId("no-finance-approver-warning")).toContainText(ORGADMINS_MSG);
  await shot(a.page, "AM2-1-user-management-two-admins");
  await a.page.goto(approvalsUrl("credit"));
  await expect(await openLearnMore(a.page)).toContainText(ORGADMINS_MSG);
  await expect(a.page.getByTestId("fallback-banner")).toHaveCount(1);
  await expect(await approveButton(a.page, cn.credit_note_number)).toBeDisabled();
  await shot(a.page, "AM2-2-creator-cannot-approve");
  const refused = await be(a.ctx, a.token, "POST", `/api/v1/approvals/credit_note/${cn.id}/approve`, {});
  expect(refused.status).toBe(403);
  await a.ctx.close();

  const b = await as(browser, TWO_B);
  await b.page.goto(approvalsUrl("credit"));
  await (await approveButton(b.page, cn.credit_note_number)).click();
  await confirmDialog(b.page).getByRole("button", { name: "Approve" }).click();
  await expect(confirmDialog(b.page)).toBeHidden();
  await expect(b.page.getByText(/ approved\.$/).first()).toBeVisible();
  await shot(b.page, "AM2-3-other-admin-approved");
  await b.ctx.close();
});

test("AM3 org with a Finance Approver: no banner", async ({ browser }) => {
  const admin = await as(browser, WITH_FA);
  await admin.page.goto("/organization-admin/users");
  await expect(admin.page.getByRole("heading", { name: /User/ }).first()).toBeVisible();
  await expect(admin.page.getByTestId("no-finance-approver-warning")).toHaveCount(0);
  await shot(admin.page, "AM3-1-user-management-with-fa");
  await admin.page.goto("/billing/approvals");
  await expect(admin.page.getByRole("heading", { name: "Approvals", exact: true })).toBeVisible();
  await expect(admin.page.getByTestId("fallback-banner")).toHaveCount(0);
  await expect(admin.page.getByRole("link", { name: "Add a Finance Approver" })).toHaveCount(0);
  await shot(admin.page, "AM3-2-approvals-with-fa");
  await admin.ctx.close();
});

// ───────────────────────────── TAX GOVERNANCE ─────────────────────────────
const SECTION_KEYS = ["overview", "entities", "registrations", "classification", "customers", "providers", "rates", "mfa", "review",
  "transactions", "failed-calculations", "remediation", "reports", "liabilities", "rule-history", "india-evidence", "shadow", "retro",
  "approvals", "activations", "regime"];

test("TG1 header text; an entity named NA shows Details missing and Complete details with a working link", async ({ browser }) => {
  const us = await as(browser, US_ADMIN);
  await us.page.goto("/billing/tax/governance/overview");
  await us.page.getByRole("button", { name: "How tax works" }).click();   // the routing text moved into this panel (24 Dec 2026)
  await expect(us.page.getByRole("dialog", { name: "How tax works" }).getByText("Tax activations are approved by Zoiko. Other proposals are approved by your Finance Approver, or, if you have none, by another Org Admin")).toBeVisible();
  await us.page.keyboard.press("Escape");
  await expect(us.page.getByText("Details missing")).toBeVisible();
  await shot(us.page, "TG1-1-complete-this-entity");
  await us.page.getByRole("link", { name: "Complete details" }).first().click();   // the attention row and the entity card both link to Legal entities
  await expect(us.page).toHaveURL(/\/billing\/tax\/governance\/entities/);
  await expect(us.page.getByRole("heading", { name: /Legal entities/ }).first()).toBeVisible();
  await shot(us.page, "TG1-2-entities-screen");
  await us.ctx.close();
});

test("TG2 one tab per group; provider pages hidden for a legacy org, shown for a governed one", async ({ browser }) => {
  const tabs = (page) => page.getByRole("navigation", { name: "Tax governance sections" });
  const legacy = await as(browser, IN_ADMIN);
  await legacy.page.goto("/billing/tax/governance/overview");
  await expect(tabs(legacy.page)).toBeVisible();
  await expect(tabs(legacy.page).getByRole("link")).toHaveText(["Overview", "Setup", "Activity", "Reports", "Advanced"]);
  await shot(legacy.page, "TG2-1-legacy-org-tabs");
  await legacy.page.goto("/billing/tax/governance/entities");
  const setup = legacy.page.getByRole("navigation", { name: "Setup pages" });
  await expect(setup.getByRole("link", { name: "Provider connections" })).toHaveCount(0);
  await expect(setup.getByRole("link", { name: "Reference rates" })).toBeVisible();
  await legacy.page.goto("/billing/tax/governance/review");
  const act = legacy.page.getByRole("navigation", { name: "Activity pages" });
  await expect(act.getByRole("link", { name: "Provider transactions" })).toHaveCount(0);
  await expect(act.getByRole("link", { name: "Failed calculations" })).toHaveCount(0);
  await shot(legacy.page, "TG2-2-legacy-activity-list");
  await legacy.ctx.close();

  const gov = await as(browser, WITH_FA);
  await gov.page.goto("/billing/tax/governance/entities");
  await expect(gov.page.getByRole("navigation", { name: "Setup pages" }).getByRole("link", { name: "Provider connections" })).toBeVisible();
  await gov.page.goto("/billing/tax/governance/review");
  const gact = gov.page.getByRole("navigation", { name: "Activity pages" });
  await expect(gact.getByRole("link", { name: "Failed calculations" })).toBeVisible();
  await expect(gact.getByRole("link", { name: "Provider transactions" })).toBeVisible();
  await shot(gov.page, "TG2-3-governed-org-tabs");
  await gov.ctx.close();
});

test("TG3 the Finance Approver queue route redirects to Approvals; every route loads; one sidebar item highlighted", async ({ browser }) => {
  const gov = await as(browser, WITH_FA);
  await gov.page.goto("/billing/tax/governance/approvals");
  await expect(gov.page).toHaveURL(/\/billing\/approvals$/);
  await expect(gov.page.getByRole("heading", { name: "Approvals", exact: true })).toBeVisible();
  await shot(gov.page, "TG3-1-approvals-redirect");
  for (const key of SECTION_KEYS.filter((k) => k !== "approvals")) {
    await gov.page.goto(`/billing/tax/governance/${key}`);
    await expect(gov.page, `route ${key} stays`).toHaveURL(new RegExp(`/billing/tax/governance/${key}$`));
    await expect(gov.page.getByRole("heading", { name: /^Tax (governance|overview)$/ }).first(), `heading on ${key} (url ${gov.page.url()})`).toBeVisible();
    const current = gov.page.locator("aside [data-nav-current='true']");
    await expect(current, `sidebar items highlighted on ${key}`).toHaveCount(1).catch(async (e) => {
      notes.push(`TG3: route ${key}: ${await current.count()} sidebar items marked current (expected 1)`);
      throw e;
    });
    await expect(current).toContainText(key === "overview" ? "Tax overview" : "Governed tax");    // the governed Overview page is Tax overview
  }
  await gov.page.goto("/billing/approvals");
  await expect(gov.page.locator("aside [data-nav-current='true']")).toHaveCount(1);
  await gov.ctx.close();
});

// ───────────────────────────── ACCOUNTING EXPORT ─────────────────────────────
function zipSummary(file) {
  return JSON.parse(execFileSync(PY, ["-I", fileURLToPath(new URL("./verify_export_zip.py", import.meta.url)), file], { encoding: "utf8" }));
}
async function exportApi(who, body) {
  const res = await who.ctx.request.fetch(`${API}/billing/accounting-export/v2/download`, {
    method: "POST", data: body, headers: { authorization: `Bearer ${who.token}` } });
  return res;
}

test("AE1 seller dropdown defaults to primary; the package holds only that seller's documents; a foreign seller is 404", async ({ browser }) => {
  const admin = await as(browser, WITH_FA);
  const ctxInfo = await be(admin.ctx, admin.token, "GET", "/billing/accounting-export/context");
  expect(ctxInfo.status).toBe(200);
  const { sellers, default_seller_id } = ctxInfo.body;
  expect(sellers.length).toBeGreaterThanOrEqual(2);
  await admin.page.goto("/organization-admin/accounting-export");
  await expect(admin.page.getByRole("heading", { name: "Accounting export" })).toBeVisible();
  const select = admin.page.locator("#export-seller");
  await expect(select).toHaveValue(String(default_seller_id));
  await expect(select.locator("option:checked")).toContainText("primary");
  await shot(admin.page, "AE1-1-seller-defaults-to-primary");

  const body = { period_start: "2026-01-01", period_end: "2026-12-31" };
  const per = {};
  for (const s of sellers) {
    const res = await exportApi(admin, { ...body, seller_entity_id: s.id });
    expect(res.status(), `seller ${s.entity_code}`).toBe(200);
    const f = `${OUT}seller-${s.entity_code}.zip`;
    writeFileSync(f, await res.body());
    per[s.entity_code] = zipSummary(f);
  }
  const all = await exportApi(admin, body);
  writeFileSync(`${OUT}seller-all.zip`, await all.body());
  const total = zipSummary(`${OUT}seller-all.zip`);
  for (const s of sellers) {
    const sellerIds = per[s.entity_code].seller_ids;
    for (const id of sellerIds) if (id !== null) expect(id, `only ${s.entity_code} documents`).toBe(s.id);
  }
  const sum = Object.values(per).reduce((n, p) => n + p.documents.invoice, 0);
  notes.push(`AE1 invoice counts per seller ${JSON.stringify(Object.fromEntries(Object.entries(per).map(([k, v]) => [k, v.documents.invoice])))} total ${total.documents.invoice}`);
  expect(sum).toBe(total.documents.invoice);
  expect(Math.max(...Object.values(per).map((p) => p.documents.invoice))).toBeLessThan(total.documents.invoice);   // the filter really filters

  const usAdmin = await as(browser, US_ADMIN);
  const ent = await be(usAdmin.ctx, usAdmin.token, "GET", "/api/v1/tax/legal-entities");
  const foreign = (ent.body.items || ent.body)[0].id;
  const nf = await exportApi(admin, { ...body, seller_entity_id: foreign });
  expect(nf.status()).toBe(404);
  await usAdmin.ctx.close(); await admin.ctx.close();
});

test("AE2 environment and destination; package is primary and its manifest hashes match; legacy JSON under Legacy format", async ({ browser }) => {
  const admin = await as(browser, WITH_FA);
  await admin.page.goto("/organization-admin/accounting-export");
  const ctxList = admin.page.getByRole("list", { name: "Export context" }).or(admin.page.locator("dl[aria-label='Export context']"));
  await expect(ctxList).toContainText("Environment");
  const env = await ctxList.locator("div").filter({ hasText: /^Environment/ }).locator("dd").innerText();
  expect(env.trim()).not.toMatch(/Not recorded|^—$/);
  expect(env.trim().length).toBeGreaterThan(2);
  await expect(ctxList.locator("div").filter({ hasText: /^Destination/ }).locator("dd")).toHaveText("File download");
  await expect(admin.page.getByRole("button", { name: "Download CSV + JSON package" })).toBeVisible();
  const legacy = admin.page.getByTestId("legacy-format");
  expect(await legacy.evaluate((el) => el.open)).toBe(false);
  await expect(admin.page.getByRole("button", { name: "Download JSON file (legacy)" })).toBeHidden();
  await admin.page.locator("#export-from").fill("01/01/2026");
  await admin.page.locator("#export-to").fill("31/12/2026");
  await shot(admin.page, "AE2-1-export-details-and-package");
  const [dl] = await Promise.all([admin.page.waitForEvent("download"), admin.page.getByRole("button", { name: "Download CSV + JSON package" }).click()]);
  expect(dl.suggestedFilename()).toMatch(/\.zip$/);
  const f = `${OUT}ui-package.zip`;
  await dl.saveAs(f);
  const s = zipSummary(f);
  expect(s.hashes_match, JSON.stringify(s.mismatches)).toBe(true);
  expect(s.files).toEqual(expect.arrayContaining(["manifest.json"]));
  expect(s.files.some((n) => n.endsWith(".csv"))).toBe(true);
  await expect(admin.page.getByText(/Downloaded the CSV and JSON package/)).toBeVisible();
  await shot(admin.page, "AE2-2-package-downloaded");

  await legacy.locator("summary").click();
  const [dl2] = await Promise.all([admin.page.waitForEvent("download"), admin.page.getByRole("button", { name: "Download JSON file (legacy)" }).click()]);
  expect(dl2.suggestedFilename()).toMatch(/\.json$/);
  await shot(admin.page, "AE2-3-legacy-format");
  await admin.ctx.close();
});

test("AE3 dates dd/mm/yyyy for an IN org and mm/dd/yyyy for a US org", async ({ browser }) => {
  const inn = await as(browser, IN_ADMIN);
  await inn.page.goto("/organization-admin/accounting-export");
  await expect(inn.page.locator("#export-from")).toHaveAttribute("placeholder", "dd/mm/yyyy");
  await inn.page.locator("#export-from").fill("31/12/2026");
  await expect(inn.page.getByText("Use dd/mm/yyyy.")).toHaveCount(0);
  await inn.page.locator("#export-to").fill("12/31/2026");                                        // not a date in dd/mm/yyyy
  await expect(inn.page.getByText("Use dd/mm/yyyy.")).toBeVisible();
  await inn.page.locator("#export-to").fill("31/12/2026");
  await shot(inn.page, "AE3-1-in-org-dates");
  await inn.ctx.close();
  const us = await as(browser, US_ADMIN);
  await us.page.goto("/organization-admin/accounting-export");
  await expect(us.page.locator("#export-from")).toHaveAttribute("placeholder", "mm/dd/yyyy");
  await us.page.locator("#export-from").fill("12/31/2026");
  await expect(us.page.getByText("Use mm/dd/yyyy.")).toHaveCount(0);
  await us.page.locator("#export-to").fill("31/12/2026");                                         // not a date in mm/dd/yyyy
  await expect(us.page.getByText("Use mm/dd/yyyy.")).toBeVisible();
  await us.page.locator("#export-to").fill("12/31/2026");
  await shot(us.page, "AE3-2-us-org-dates");
  await us.ctx.close();
});

test("AE4 downloads history shows who/when/format/file/seller/period; ZoikoSuite actions disabled with a tooltip", async ({ browser }) => {
  const admin = await as(browser, WITH_FA);
  await admin.page.goto("/organization-admin/accounting-export");
  const table = admin.page.getByRole("table").filter({ hasText: "Downloaded by" });
  await expect(table).toBeVisible();
  for (const h of ["Downloaded", "Downloaded by", "Format", "File", "Seller", "Period"]) await expect(table.getByRole("columnheader", { name: h, exact: true })).toBeVisible();
  await expect(table.getByRole("row")).not.toHaveCount(1);                                         // at least one download row
  await expect(table).toContainText("Olive Admin");
  const send = admin.page.getByRole("button", { name: "Send to ZoikoSuite" });
  await expect(send).toBeDisabled();
  await expect(admin.page.getByRole("button", { name: "Check connection" })).toBeDisabled();
  expect((await send.getAttribute("title")) || "").toMatch(/.{10,}/);
  await shot(admin.page, "AE4-1-downloads-history-and-zoikosuite");
  await admin.ctx.close();
});

// ───────────────────────────── QUANTITIES & PER-UNIT ─────────────────────────────
test("QU1 quantity 2.5 accepted, 2.555 refused (API 422 and the invoice screen)", async ({ browser }) => {
  const billing = await as(browser, "billing@zoikolocal.com");
  const product = await ensureMeter(billing);
  const ok = await be(billing.ctx, billing.token, "POST", "/billing/pricing-plans/resolve", { product_id: product.id, quantity: "2.5" });
  expect(ok.status, JSON.stringify(ok.body)).toBe(200);
  const bad = await be(billing.ctx, billing.token, "POST", "/billing/pricing-plans/resolve", { product_id: product.id, quantity: "2.555" });
  expect(bad.status, JSON.stringify(bad.body)).toBe(422);

  const cid = await customerOf(billing);
  await billing.page.goto(`/billing/invoices/create?customer_id=${cid}`);
  await expect(billing.page.getByText(/Step 1 of 7/).locator("visible=true").first()).toBeVisible();
  for (const step of [2, 3]) {
    await billing.page.getByRole("button", { name: "Next" }).click();
    await expect(billing.page.getByText(new RegExp(`Step ${step} of 7`)).locator("visible=true").first()).toBeVisible();
  }
  await billing.page.getByPlaceholder("Search products to add...").fill("PR202");
  await billing.page.getByText("PR202 Consulting hours").first().click();
  await billing.page.getByRole("button", { name: "Add Selected" }).click();
  const qty = billing.page.getByLabel("Quantity for item 1");
  await qty.fill("2.5");
  await expect(billing.page.getByText("Quantity can have at most 2 decimal places")).toHaveCount(0);
  await qty.fill("2.555");
  await expect(billing.page.getByText("Quantity can have at most 2 decimal places")).toBeVisible();
  await shot(billing.page, "QU1-1-2-555-refused");
  await qty.fill("2.5");
  await expect(billing.page.getByText("Quantity can have at most 2 decimal places")).toHaveCount(0);
  await shot(billing.page, "QU1-2-2-5-accepted");
  await billing.ctx.close();
});

test("QU2 sidebar shows Per-unit products; the price preview says nothing is recorded or billed", async ({ browser }) => {
  const billing = await as(browser, "billing@zoikolocal.com");
  await billing.page.goto("/billing/dashboard");
  await billing.page.locator("aside").getByRole("button", { name: "Products", exact: true }).click();          // the group is collapsed by default
  const link = billing.page.locator("aside").getByRole("link", { name: "Per-unit products" });
  await expect(link).toBeVisible();
  await link.click();
  await expect(billing.page).toHaveURL(/\/billing\/usage-billing/);
  await expect(billing.page.getByRole("heading", { name: "Per-unit products" }).first()).toBeVisible();
  await shot(billing.page, "QU2-1-per-unit-products");
  const meter = await ensureMeter(billing);
  await billing.page.reload();
  await billing.page.getByRole("button", { name: `Test ${meter.name}` }).click();
  const dlg = billing.page.getByRole("dialog", { name: "Price preview" });
  await expect(dlg).toContainText("Preview only. Nothing is recorded or billed.");
  await dlg.getByRole("spinbutton").fill("2.5");
  await shot(billing.page, "QU2-2-price-preview");
  await billing.ctx.close();
});

// ───────────────────────────── ACCESSIBILITY ─────────────────────────────
const AXE_PAGES = [
  ["Zoiko staff (A)", A, "/super-admin/zoiko-staff", /Zoiko staff/],
  ["MFA setup (legacy admin)", "legacy-admin@zoikolocal.com", "/auth/mfa-required", /Set up your authenticator/],
  ["Users (sole admin)", SOLE, "/organization-admin/users", /User/],
  ["Approvals (sole admin)", SOLE, "/billing/approvals", /Approvals/],
  ["Approvals (two admins)", TWO_A, "/billing/approvals", /Approvals/],
  ["Approvals (with FA)", WITH_FA, "/billing/approvals", /Approvals/],
  ["Tax governance overview (NA entity)", US_ADMIN, "/billing/tax/governance/overview", /Details missing/],
  ["Tax governance overview (legacy)", IN_ADMIN, "/billing/tax/governance/overview", /Tax overview/],
  ["Tax governance overview (governed)", WITH_FA, "/billing/tax/governance/overview", /Tax overview/],
  ["Accounting export (IN)", IN_ADMIN, "/organization-admin/accounting-export", /Accounting export/],
  ["Accounting export (US)", US_ADMIN, "/organization-admin/accounting-export", /Accounting export/],
  ["Accounting export (governed org)", WITH_FA, "/organization-admin/accounting-export", /Downloaded by/],
  ["Per-unit products", "billing@zoikolocal.com", "/billing/usage-billing", /Per-unit products/],
  ["Pricing plans (products)", "billing@zoikolocal.com", "/billing/products/pricing-plans", /Pricing model/],
];
test.describe("AX", () => {
test.describe.configure({ mode: "default" });                        // one page failing must not skip the others
for (const [name, login, path, proof] of AXE_PAGES) {
  test(`AX ${name}: no serious or critical axe violations`, async ({ browser }, testInfo) => {
    const who = await as(browser, login);
    await who.page.goto(path);
    await expect(who.page.getByText(proof).first()).toBeVisible({ timeout: 60_000 });
    await who.page.waitForLoadState("networkidle", { timeout: 5000 }).catch(() => {});
    await who.page.waitForTimeout(800);
    const violations = await runAxe(who.page);
    await testInfo.attach("axe.json", { body: JSON.stringify(violations, null, 2), contentType: "application/json" });
    for (const v of violations) {
      const line = `AXE [${name}] ${v.impact} ${v.id} x${v.count}: ${v.help} :: ${v.nodes[0]?.target}`;
      console.log(line);
      notes.push(line);
    }
    expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical"), `serious/critical on ${name}`).toEqual([]);
    await who.ctx.close();
  });
}
});

test.afterAll(() => {
  console.log("\nPOST-RELEASE 202 NOTES:\n" + (notes.length ? notes.map((n) => `  - ${n}`).join("\n") : "  none"));
});
void PASSWORD;
