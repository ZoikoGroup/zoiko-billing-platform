// R3-20: axe-core accessibility scan (WCAG 2.0/2.1/2.2 A and AA tags) of every Round 2 and Round 3 screen, in a REAL
// browser, so colour contrast, target size and visibility ARE measured (the jsdom tests cannot). serious and
// critical violations fail the test; minor and moderate ones are printed and attached so they can be triaged.
import { expect, test } from "@playwright/test";
import { loginAs, runAxe } from "./helpers.js";

const ADMIN = "platform-admin@zoikolocal.com";
const SCREENS = [
  // [name, login, path, text that proves the screen (not an access-denied page) rendered]
  ["Platform Roles", ADMIN, "/super-admin/platform-roles", /Platform roles/i],
  ["Certification modes + unmatched scopes", ADMIN, "/super-admin/certification-modes", /Certification modes/i],
  ["Tenant Approvals", "tenant-tax-approver@zoikolocal.com", "/super-admin/tax-approvals", /Tenant approvals/i],
  ["Compliance Dashboard", "auditor@zoikolocal.com", "/super-admin/tax-compliance", /Compliance/i],
  ["Certification & Release", "release-signatory@zoikolocal.com", "/super-admin/tax-certification", /Certification/i],
  ["Webhook Inbox", "reliability-operator@zoikolocal.com", "/super-admin/webhook-inbox", /Webhook/i],
  ["Stripe (merged)", "org-admin@zoikolocal.com", "/organization-admin/stripe-onboarding", /Stripe/i],
  ["Payout Reconciliation", "org-admin@zoikolocal.com", "/organization-admin/payout-reconciliation", /Payout reconciliation/i],
  ["Accounting Export", "org-admin@zoikolocal.com", "/organization-admin/accounting-export", /Accounting export/i],
  ["Tax Governance: overview", "org-admin@zoikolocal.com", "/billing/tax/governance/overview", /Tax overview/i],
  ["Tax Governance: legal entities", "org-admin@zoikolocal.com", "/billing/tax/governance/entities", /Legal entities/i],
  ["Tax Governance: registrations", "org-admin@zoikolocal.com", "/billing/tax/governance/registrations", /Registrations and legal bases/i],
  ["Tax Governance: activations", "org-admin@zoikolocal.com", "/billing/tax/governance/activations", /Activations/i],
  ["Tax Governance: regime", "org-admin@zoikolocal.com", "/billing/tax/governance/regime", /Regime/i],
  ["Tax Governance: MFA", "org-admin@zoikolocal.com", "/billing/tax/governance/mfa", /MFA/i],
  ["Debit notes list", "billing@zoikolocal.com", "/billing/debit-notes", /Debit notes/i],
  ["Debit note detail", "billing@zoikolocal.com", "/billing/debit-notes/1", /DEMO-DN-0001/],
  ["Tax Exceptions", "billing@zoikolocal.com", "/billing/tax/exceptions", /Tax exceptions/i],
];

for (const [name, login, path, proof] of SCREENS) {
  test(`axe: ${name}`, async ({ browser }, testInfo) => {
    const ctx = await browser.newContext();
    await loginAs(ctx, login);
    const page = await ctx.newPage();
    await page.goto(path);
    await expect(page.getByText(proof).first()).toBeVisible({ timeout: 60_000 });
    if (name.startsWith("Certification modes")) await expect(page.getByRole("heading", { name: "Unmatched certification scopes" })).toBeVisible();
    // Bounded: organisation pages poll the API (approval counts etc.), so "network idle" may never come. Without a limit this
    // waited for the whole test timeout, which looked like a frozen page from the 7th test on (the first org-admin screens).
    await page.waitForLoadState("networkidle", { timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(800);                       // let lists settle
    const violations = await runAxe(page);
    await testInfo.attach("axe-violations.json", { body: JSON.stringify(violations, null, 2), contentType: "application/json" });
    for (const v of violations) console.log(`AXE [${name}] ${v.impact} ${v.id} x${v.count}: ${v.help} :: ${v.nodes[0]?.target} :: ${v.nodes[0]?.html} :: ${v.nodes[0]?.why}`);
    const blocking = violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(blocking, `serious/critical violations on ${name}`).toEqual([]);
    await ctx.close();
  });
}

test("axe: Tax Governance add-entity dialog and the MFA step-up prompt", async ({ browser }) => {
  const ctx = await browser.newContext();
  await loginAs(ctx, "org-admin@zoikolocal.com");
  const page = await ctx.newPage();
  await page.goto("/billing/tax/governance/entities");
  await page.getByRole("button", { name: "Add entity" }).click();
  await expect(page.getByRole("dialog", { name: "Add a seller entity" })).toBeVisible();
  const dialog = await runAxe(page);
  const blockingDialog = dialog.filter((v) => v.impact === "serious" || v.impact === "critical");
  dialog.forEach((v) => console.log(`AXE [add-entity dialog] ${v.impact} ${v.id} x${v.count}: ${v.help} :: ${v.nodes[0]?.target}`));
  expect(blockingDialog).toEqual([]);
  await ctx.close();

  const ctx2 = await browser.newContext();
  await loginAs(ctx2, "tenant-tax-approver@zoikolocal.com");
  const p2 = await ctx2.newPage();
  await p2.goto("/super-admin/tax-approvals");
  await p2.getByRole("listitem").filter({ hasText: "Legal basis #1" }).getByRole("button", { name: "Approve" }).click();
  await expect(p2.getByRole("dialog", { name: "Confirm with MFA" })).toBeVisible();
  const stepUp = await runAxe(p2);
  stepUp.forEach((v) => console.log(`AXE [step-up prompt] ${v.impact} ${v.id} x${v.count}: ${v.help} :: ${v.nodes[0]?.target}`));
  expect(stepUp.filter((v) => v.impact === "serious" || v.impact === "critical")).toEqual([]);
  await ctx2.close();
});
