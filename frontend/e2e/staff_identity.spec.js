// Separate Zoiko staff identity (22 Dec 2026). LOCAL throw-away backend only (see e2e/README.md): needs post_release_fixture.py,
// which creates dual@zoikolocal.com as BOTH a customer Org Admin and a Zoiko staff Auditor with different passwords.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { PASSWORD, WEB, loginAs, runAxe } from "./helpers.js";

test.describe.configure({ mode: "serial" });
const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/staff-identity/", import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const DUAL = "dual@zoikolocal.com", STAFF_PW = "Staff#Dual2026x";

async function shot(page, name) {
  for (const [w, h, tag] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(250);
    await page.screenshot({ path: `${SHOTS}${name}-${tag}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
const clean = (violations) => violations.filter((v) => v.impact === "serious" || v.impact === "critical");

const SAME = "same@zoikolocal.com";
const signedInRole = (page) => page.evaluate(() => JSON.parse(localStorage.getItem("zoiko_billing_user")).role);
const signOut = (page) => page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
async function submitLogin(page, email, password) {
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: /^log in$/i }).click();
}

test("one sign-in form: no Customer | Zoiko staff switch, no staff hint; passes axe; forgot password is one form", async ({ page }) => {
  await page.goto(`${WEB}/login`);
  await expect(page.getByRole("heading", { name: "Welcome back!" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Zoiko staff", exact: true })).toHaveCount(0);
  await expect(page.getByText(/Zoiko staff use/)).toHaveCount(0);
  await page.getByLabel("Work email").fill("someone@zoikogroup.com");
  await expect(page.getByTestId("staff-email-hint")).toHaveCount(0);
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "signin-one-form");
  await page.getByRole("link", { name: "Forgot password?" }).click();
  await expect(page).toHaveURL(/\/forgot-password$/);
  await expect(page.getByText("Forgot your password?")).toBeVisible();
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "forgot-password-one-form");
});

test("one email, two accounts with different passwords: each password opens its own account on the same form", async ({ page }) => {
  await page.goto(`${WEB}/login`);
  await submitLogin(page, DUAL, "wrong-password-1");
  await expect(page.getByRole("alert").filter({ hasText: "Invalid email or password." })).toBeVisible();
  await submitLogin(page, DUAL, STAFF_PW);
  await expect(page).not.toHaveURL(/\/login/);
  expect(await signedInRole(page)).toBe("super_admin");
  await signOut(page);
  await page.goto(`${WEB}/login`);
  await submitLogin(page, DUAL, PASSWORD);
  await expect(page).toHaveURL(/organization-admin/);
  expect(await signedInRole(page)).not.toBe("super_admin");
});

test("the same password on both accounts: the person chooses; staff and customer each land in their own area", async ({ page }) => {
  await page.goto(`${WEB}/login`);
  await submitLogin(page, SAME, PASSWORD);
  await expect(page.getByTestId("login-choice")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Choose how to continue" })).toBeVisible();
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "signin-choose-account");
  await page.getByRole("button", { name: /Continue as Zoiko staff/ }).click();
  await expect(page).not.toHaveURL(/\/login/);
  expect(await signedInRole(page)).toBe("super_admin");
  await signOut(page);
  await page.goto(`${WEB}/login`);
  await submitLogin(page, SAME, PASSWORD);
  await page.getByRole("button", { name: /Continue as Customer/ }).click();
  await expect(page).toHaveURL(/organization-admin/);
});

test("/super-admin/login is the same form; a staff-only account signs in there with no choice", async ({ page }) => {
  await page.goto(`${WEB}/super-admin/login`);
  await expect(page.getByRole("button", { name: "Zoiko staff", exact: true })).toHaveCount(0);
  await submitLogin(page, "platform-admin@zoikolocal.com", PASSWORD);
  await expect(page).not.toHaveURL(/\/login/);
  expect(await signedInRole(page)).toBe("super_admin");
});

test("a failed sign-in with a staff-domain email gives the same plain error (no pointer)", async ({ page }) => {
  await page.goto(`${WEB}/login`);
  await submitLogin(page, "nobody@zoikogroup.com", "wrong-password-1");
  await expect(page.getByRole("alert").filter({ hasText: /^Invalid email or password\.$/ })).toBeVisible();
});

test("Zoiko staff: the approval panel leads with who can approve; the owner checks are a collapsed section", async ({ page, context }) => {
  await loginAs(context, "platform-admin@zoikolocal.com");
  await page.goto(`${WEB}/super-admin/zoiko-staff`);
  const panel = page.getByTestId("approval-readiness");
  await expect(panel.getByRole("heading", { name: "Who can approve" })).toBeVisible();
  await expect(page.getByTestId("approvers")).toContainText("can approve this.");
  const owner = page.getByTestId("self-approval");
  await expect(owner).toContainText("Self-approval (owner route)");
  expect(await owner.evaluate((el) => el.open)).toBe(false);
  await shot(page, "why-cant-i-approve-collapsed");
  await owner.locator("summary").click();
  await expect(page.getByTestId("readiness-owner_email_configured")).toHaveAttribute("data-ok", "false");
  await expect(page.getByTestId("readiness-only_platform_administrator")).toHaveAttribute("data-ok", "false");
  await expect(page.getByTestId("readiness-only_platform_administrator")).toContainText("Another active Platform Administrator exists");
  await expect(page.getByTestId("readiness-you_are_owner")).toHaveCount(0);      // "owner approval is off" is said once
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "why-cant-i-approve");
  await page.goto(`${WEB}/super-admin/platform-roles`);
  await expect(page.getByTestId("approval-readiness")).toBeVisible();
});

test("Rollout controls: one sidebar item, Rules and Summary tabs, intro, badges, groups; /super-admin/role-alignment opens Summary", async ({ page, context }) => {
  await loginAs(context, "platform-admin@zoikolocal.com");
  await page.goto(`${WEB}/super-admin/rollout-controls`);
  await expect(page.getByTestId("rollout-intro")).toContainText("Off = today's behaviour.");
  await expect(page.getByRole("link", { name: "Role alignment" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Rollout controls" }).first()).toBeVisible();
  for (const g of ["Stripe", "Tax", "Customers & products", "Finance Approver"]) await expect(page.getByTestId(`group-${g}`)).toBeVisible();
  await expect(page.getByTestId("mode-badge").first()).toBeVisible();
  await expect(page.getByText(/Would have blocked \(last 30 days\)/).first()).toBeVisible();
  await expect(page.getByText(/Would count/)).toHaveCount(0);
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "rollout-rules");
  await page.getByTestId("tab-summary").click();
  await expect(page).toHaveURL(/\/super-admin\/role-alignment$/);
  await expect(page.getByText("Mode of each rule")).toBeVisible();
  await expect(page.getByTestId("tab-summary")).toHaveAttribute("aria-current", "page");
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "rollout-summary");
  await page.goto(`${WEB}/super-admin/role-alignment`);                             // the old address still works
  await expect(page.getByTestId("tab-summary")).toHaveAttribute("aria-current", "page");
});

test("Tax Control Center: tabs sit in the shared scroll row (current tab in view)", async ({ page, context }) => {
  await loginAs(context, "tax-publisher@zoikolocal.com");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${WEB}/super-admin/tax/retro`);
  await expect(page.getByTestId("scroll-row").first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Retroactive analyses" })).toBeInViewport();
  await page.setViewportSize({ width: 1440, height: 900 });
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "tax-control-center-tabs");
});
