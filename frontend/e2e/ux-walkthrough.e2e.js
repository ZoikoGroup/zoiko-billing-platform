// UX review walkthrough (14 Dec). LOCAL ONLY: runs against the throw-away backend/vite from e2e/README.md with the
// synthetic world from backend/scripts/seed_ux_review.py. Refuses any non-loopback base URL (helpers.js).
// Visits every screen as every role, records errors, layout overflow, no-access handling and axe results, saves
// screenshots (de-duplicated: a role's view is only saved when its text differs from one already saved) and the raw
// results to docs/ux/walkthrough.json. Not part of CI.
import { test } from "@playwright/test";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { loginAs, runAxe } from "./helpers.js";

const OUT = fileURLToPath(new URL("../../docs/ux/", import.meta.url));
const D = "zoikolocal.com";
const TENANT_ROLES = ["org-admin", "billing", "finance", "tenant-auditor"];
const PLATFORM_ROLES = ["tax-reviewer", "tax-publisher", "tenant-tax-approver", "release-signatory", "auditor", "reliability-operator", "platform-admin"];

const GOV = ["overview", "entities", "registrations", "activations", "regime", "classification", "customers", "review", "providers",
  "transactions", "rates", "reports", "liabilities", "rule-history", "india-evidence", "failed-calculations", "shadow", "remediation", "retro", "mfa"];
const TCC = ["overview", "inbox", "sources", "source-monitoring", "rates", "availability", "rule-packs", "explorer", "tax-codes", "providers",
  "fx-policy", "verification", "licences", "findings", "shadow", "retro"];

const TENANT_SCREENS = [
  ...GOV.map((s) => [`gov-${s}`, `/billing/tax/governance/${s}`]),
  ["tax-exceptions", "/billing/tax/exceptions"], ["tax-rates-legacy", "/billing/tax"], ["tax-dashboard", "/billing/tax/dashboard"],
  ["tax-configuration", "/billing/tax/configuration"], ["tax-reports", "/billing/tax/reports"], ["tax-settings", "/billing/tax/settings"],
  ["customers-list", "/billing/customers"], ["customer-profile", "/billing/customers/1"], ["products-list", "/billing/products"],
  ["quotations-list", "/billing/quotations"], ["quotation-create", "/billing/quotations/create"],
  ["invoices-list", "/billing/invoices"], ["invoice-create", "/billing/invoices/create"], ["invoice-issued", "/billing/invoices/1"],
  ["invoice-draft-governed", "/billing/invoices/4"], ["invoice-held", "/billing/invoices/5"], ["invoice-settings", "/billing/invoices/settings"],
  ["credit-notes", "/billing/credit-notes"], ["credit-note-detail", "/billing/credit-notes/1"], ["debit-notes", "/billing/debit-notes"],
  ["payments-list", "/billing/payments"], ["payments-settings", "/billing/payments/settings"],
  ["org-stripe", "/organization-admin/stripe-onboarding"], ["org-accounting-export", "/organization-admin/accounting-export"],
  ["org-payout-recon", "/organization-admin/payout-reconciliation"], ["org-support-access", "/organization-admin/privileged-access-log"],
  ["org-users", "/organization-admin/users"], ["org-dashboard", "/organization-admin/dashboard"],
];
const PLATFORM_SCREENS = [
  ...TCC.map((s) => [`tcc-${s}`, `/super-admin/tax/${s}`]),
  ["sa-tenant-approvals", "/super-admin/tax-approvals"], ["sa-compliance", "/super-admin/tax-compliance"],
  ["sa-certification", "/super-admin/tax-certification"], ["sa-market-capabilities", "/super-admin/market-capabilities"],
  ["sa-would-have-blocked", "/super-admin/would-have-blocked"], ["sa-release-evidence", "/super-admin/release-evidence"],
  ["sa-pilot-readiness", "/super-admin/pilot-readiness"], ["sa-certification-modes", "/super-admin/certification-modes"],
  ["sa-platform-roles", "/super-admin/platform-roles"], ["sa-webhook-inbox", "/super-admin/webhook-inbox"],
  ["sa-ops-health", "/super-admin/ops-health"], ["sa-reliability", "/super-admin/reliability"],
];

// UX_PASS=2 (15 Dec): re-walk the screens changed since the first pass, plus the payments-side screens the first pass lacked
// data for, as every role. Results go to walkthrough-pass2.json.
const PASS2 = process.env.UX_PASS === "2";
// UX_PASS=3 (16-17 Dec): payments, refunds, disputes-side and subscriptions screens as every tenant role, on the money seed
// (backend/scripts/seed_ux_money.py: every payment, refund and subscription state).
const PASS3 = process.env.UX_PASS === "3";
const RESULT_FILE = PASS3 ? "walkthrough-pass3.json" : PASS2 ? "walkthrough-pass2.json" : "walkthrough.json";
const PASS3_TENANT = [
  ["payments-list", "/billing/payments"], ["payments-dashboard", "/billing/payments/dashboard"], ["payment-cleared", "/billing/payments/2"],
  ["payment-pending", "/billing/payments/3"], ["payment-failed", "/billing/payments/5"], ["payment-refunded", "/billing/payments/6"],
  ["payments-settings", "/billing/payments/settings"], ["refunds-list", "/billing/refunds"], ["refunds-dashboard", "/billing/refunds/dashboard"],
  ["refund-pending", "/billing/refunds/2"], ["refund-completed", "/billing/refunds/4"], ["refund-failed", "/billing/refunds/6"],
  ["write-offs", "/billing/write-offs"], ["subscriptions-list", "/billing/subscriptions"], ["subscriptions-dashboard", "/billing/subscriptions/dashboard"],
  ["subscription-active", "/billing/subscriptions/2"], ["subscription-paused", "/billing/subscriptions/3"], ["subscription-past-due", "/billing/subscriptions/4"],
  ["subscription-cancelled", "/billing/subscriptions/5"], ["subscription-plans", "/billing/subscriptions/plans"],
  ["subscription-create", "/billing/subscriptions/create"], ["subscription-reports", "/billing/subscriptions/reports"], ["subscription-settings", "/billing/subscriptions/settings"],
];
const PASS2_TENANT = [
  ...["overview", "registrations", "activations", "approvals", "review", "reports"].map((s) => [`gov-${s}`, `/billing/tax/governance/${s}`]),
  ["tax-legacy", "/billing/tax"], ["customers-list", "/billing/customers"], ["invoice-issued", "/billing/invoices/1"],
  ["payments-list", "/billing/payments"], ["refunds-list", "/billing/refunds"], ["subscriptions-list", "/billing/subscriptions"],
  ["subscription-detail", "/billing/subscriptions/1"], ["subscription-plans", "/billing/subscriptions/plans"],
  ["credit-notes", "/billing/credit-notes"], ["credit-note-detail", "/billing/credit-notes/1"],
  ["org-stripe", "/organization-admin/stripe-onboarding"], ["org-accounting-export", "/organization-admin/accounting-export"],
  ["org-payout-recon", "/organization-admin/payout-reconciliation"], ["org-support-access", "/organization-admin/privileged-access-log"],
];
const PASS2_PLATFORM = [
  ["sa-role-alignment", "/super-admin/role-alignment"], ["sa-pilot-readiness", "/super-admin/pilot-readiness"],
  ["sa-webhook-inbox", "/super-admin/webhook-inbox"], ["sa-market-capabilities", "/super-admin/market-capabilities"],
  ["sa-ops-health", "/super-admin/ops-health"],
];

const NO_ACCESS = /no access|not have access|don't have access|not authori[sz]ed|forbidden|not permitted|permission/i;
const results = existsSync(OUT + RESULT_FILE) ? JSON.parse(readFileSync(OUT + RESULT_FILE, "utf8")) : [];   // resumable
const done = new Set(results.map((r) => `${r.role}|${r.screen}|${r.kind}`));
const seenText = new Map();                      // screen|width -> Set(hash)

async function visit(browser, role, id, path, kind) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const email = `${role}@${D}`;
  await loginAs(context, email);
  const page = await context.newPage();
  const rec = { screen: id, path, role, kind, console: [], pageerrors: [], failed: [], http: [] };
  page.on("console", (m) => { if (m.type() === "error") rec.console.push(m.text().slice(0, 200)); });
  page.on("pageerror", (e) => rec.pageerrors.push(String(e).slice(0, 200)));
  page.on("requestfailed", (r) => rec.failed.push(`${r.method()} ${r.url().replace(/^https?:\/\/[^/]+/, "")} ${r.failure()?.errorText || ""}`.slice(0, 160)));
  page.on("response", (r) => { if (r.status() >= 400) rec.http.push(`${r.status()} ${r.request().method()} ${r.url().replace(/^https?:\/\/[^/]+/, "").slice(0, 120)}`); });
  try {
    await page.goto(path, { waitUntil: "domcontentloaded", timeout: 30000 });
    await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
    await page.waitForTimeout(600);
    const info = await page.evaluate(() => ({
      url: location.pathname + location.search,
      h1: (document.querySelector("h1")?.textContent || "").trim().slice(0, 80),
      text: (document.querySelector("main")?.innerText || document.body.innerText || "").slice(0, 4000),
      loading: /loading|please wait/i.test(document.body.innerText) && document.body.innerText.length < 400,
      overflowX: document.documentElement.scrollWidth - window.innerWidth,
    }));
    rec.finalUrl = info.url; rec.h1 = info.h1; rec.overflow = info.overflowX > 2; rec.blank = info.text.trim().length < 40;
    rec.loadingForever = info.loading; rec.noAccessText = NO_ACCESS.test(info.text);
    rec.redirected = info.url.split("?")[0] !== path.split("?")[0];
    rec.errorBoundary = /something went wrong|unexpected error|application error/i.test(info.text);
    const hash = createHash("md5").update(info.text.replace(/\d+/g, "#")).digest("hex");
    rec.textHash = hash.slice(0, 8);
    rec.snippet = info.text.replace(/\s+/g, " ").slice(0, 160);
    for (const [w, h] of [[1440, 900], [390, 844]]) {
      await page.setViewportSize({ width: w, height: h });
      await page.waitForTimeout(250);
      if (w === 390) rec.overflowNarrow = (await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)) > 2;
      const key = `${id}|${w}`;
      const set = seenText.get(key) || new Set();
      if (!set.has(hash) && set.size < 2) {
        set.add(hash); seenText.set(key, set);
        const dir = `${OUT}screenshots/${id}/`;
        mkdirSync(dir, { recursive: true });
        await page.screenshot({ path: `${dir}${role}-${w}.png` });
        (rec.shots ||= []).push(`${id}/${role}-${w}.png`);
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    if (!rec.redirected && !rec.noAccessText && !rec.blank) {
      rec.axe = (await runAxe(page).catch((e) => [{ id: "axe-error", impact: "n/a", help: String(e).slice(0, 80), count: 0 }]))
        .map((v) => ({ id: v.id, impact: v.impact, count: v.count, help: v.help }));
    }
  } catch (e) {
    rec.error = String(e).slice(0, 200);
  }
  await context.close();
  results.push(rec);
}

test.describe.configure({ mode: "serial" });
test.use({ launchOptions: { args: ["--disable-gpu", "--disable-dev-shm-usage", "--disable-features=Vulkan"] }, trace: "off", screenshot: "off" });

test("walk every screen as every role", async ({ browser }) => {
  test.setTimeout(3 * 60 * 60 * 1000);
  mkdirSync(OUT, { recursive: true });
  const jobs = [];
  if (PASS3) {
    for (const r of TENANT_ROLES) for (const [id, p] of PASS3_TENANT) jobs.push([r, id, p, "tenant-screen"]);
  } else if (PASS2) {
    for (const r of TENANT_ROLES) for (const [id, p] of PASS2_TENANT) jobs.push([r, id, p, "tenant-screen"]);
    for (const r of ["auditor", "reliability-operator", "tax-publisher", "release-signatory"]) for (const [id, p] of PASS2_PLATFORM) jobs.push([r, id, p, "platform-screen"]);
  } else for (const r of TENANT_ROLES) for (const [id, p] of TENANT_SCREENS) jobs.push([r, id, p, "tenant-screen"]);
  // TCC sections belong to tax_reviewer / tax_publisher; other platform roles are sampled (every 2nd screen) to bound run time.
  if (!PASS2 && !PASS3) for (const r of PLATFORM_ROLES) PLATFORM_SCREENS.forEach(([id, p], i) => {
    const tcc = id.startsWith("tcc-");
    if (tcc && !["tax-reviewer", "tax-publisher"].includes(r)) return;
    if (!["tax-reviewer", "tax-publisher"].includes(r) && i % 2) return;
    jobs.push([r, id, p, "platform-screen"]);
  });
  // wrong-side direct URLs: tenant roles on platform URLs, platform roles on tenant URLs
  if (!PASS2 && !PASS3) for (const r of TENANT_ROLES) for (const [id, p] of PLATFORM_SCREENS.filter((_, i) => i % 8 === 0)) jobs.push([r, id, p, "wrong-side"]);
  if (!PASS2 && !PASS3) for (const r of PLATFORM_ROLES) for (const [id, p] of TENANT_SCREENS.filter((_, i) => i % 14 === 0)) jobs.push([r, id, p, "wrong-side"]);
  let n = 0;
  const limit = Number(process.env.UX_LIMIT || jobs.length);
  for (const [role, id, path, kind] of jobs.slice(0, limit)) {
    if (done.has(`${role}|${id}|${kind}`)) continue;
    await visit(browser, role, id, path, kind);
    if (++n % 5 === 0) writeFileSync(`${OUT}${RESULT_FILE}`, JSON.stringify(results));
  }
  writeFileSync(`${OUT}${RESULT_FILE}`, JSON.stringify(results));
});
