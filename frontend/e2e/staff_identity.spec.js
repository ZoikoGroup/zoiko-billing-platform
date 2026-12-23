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

test("the sign-in page has a Customer | Zoiko staff switch; the staff view and its forgot-password page pass axe", async ({ page }) => {
  await page.goto(`${WEB}/login`);
  await expect(page.getByRole("button", { name: "Customer", exact: true })).toHaveAttribute("aria-pressed", "true");
  await shot(page, "signin-customer");
  await page.getByRole("button", { name: "Zoiko staff", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Zoiko staff sign-in" })).toBeVisible();
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "staff-login");
  await page.getByRole("link", { name: "Forgot your staff password?" }).click();
  await expect(page).toHaveURL(/\/super-admin\/forgot-password$/);
  await expect(page.getByText("Forgot your Zoiko staff password?")).toBeVisible();
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "staff-forgot-password");
});

test("one email, two accounts: each opens only on its own page with its own password", async ({ page }) => {
  // customer page: staff password refused, customer password works
  await page.goto(`${WEB}/login`);
  await page.getByLabel("Work email").fill(DUAL);
  await page.getByLabel("Password", { exact: true }).fill(STAFF_PW);
  await page.getByRole("button", { name: /^log in$/i }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Invalid email or password." })).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: /^log in$/i }).click();
  await expect(page).toHaveURL(/organization-admin/);
  // sign out, then the staff page: customer password refused, staff password works
  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  await page.goto(`${WEB}/super-admin/login`);
  await page.getByLabel("Zoiko work email").fill(DUAL);
  await page.getByLabel("Staff password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in as Zoiko staff" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Invalid email or password." })).toBeVisible();
  await page.getByLabel("Staff password").fill(STAFF_PW);
  await page.getByRole("button", { name: "Sign in as Zoiko staff" }).click();
  await expect(page).not.toHaveURL(/super-admin\/login/);
  const user = await page.evaluate(() => JSON.parse(localStorage.getItem("zoiko_billing_user")));
  expect(user.role).toBe("super_admin");
});

test("a staff session that opens /login is sent to the staff sign-in with a notice", async ({ page }) => {
  await page.goto(`${WEB}/login`);
  await page.evaluate(() => localStorage.setItem("zoiko_billing_user", JSON.stringify({ id: 1, role: "super_admin" })));
  await page.goto(`${WEB}/login`);
  await expect(page).toHaveURL(/\/super-admin\/login$/);
  await expect(page.getByTestId("staff-login-notice")).toBeVisible();
  expect(clean(await runAxe(page))).toEqual([]);
  await shot(page, "staff-login-notice");
});

test("staff sign in from /login with the switch; a customer is unaffected; /super-admin/login is the same page", async ({ page }) => {
  await page.goto(`${WEB}/login`);
  // the staff-domain hint (domain only) appears for a staff domain email, and its link switches the option
  await page.getByLabel("Work email").fill("someone@zoikogroup.com");
  await expect(page.getByTestId("staff-email-hint")).toBeVisible();
  await shot(page, "signin-staff-domain-hint");
  await page.getByRole("button", { name: "Switch to Zoiko staff." }).click();
  await expect(page.getByRole("button", { name: "Zoiko staff", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.getByLabel("Zoiko work email").fill(DUAL);
  await page.getByLabel("Staff password").fill(STAFF_PW);
  await page.getByRole("button", { name: "Sign in as Zoiko staff" }).click();
  await expect(page).not.toHaveURL(/\/login/);
  expect((await page.evaluate(() => JSON.parse(localStorage.getItem("zoiko_billing_user")))).role).toBe("super_admin");
  // the same choice is remembered on this device
  await page.evaluate(() => { localStorage.removeItem("zoiko_billing_user"); localStorage.removeItem("zoiko_billing_access"); localStorage.removeItem("zoiko_billing_refresh"); });
  await page.goto(`${WEB}/login`);
  await expect(page.getByRole("button", { name: "Zoiko staff", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.goto(`${WEB}/super-admin/login`);
  await expect(page.getByRole("button", { name: "Zoiko staff", exact: true })).toHaveAttribute("aria-pressed", "true");
  // a customer on the Customer option is unaffected
  await page.getByRole("button", { name: "Customer", exact: true }).click();
  await page.getByLabel("Work email").fill(DUAL);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: /^log in$/i }).click();
  await expect(page).toHaveURL(/organization-admin/);
});

test("a failed Customer sign-in with a staff-domain email points to the staff option, with the same plain error", async ({ page }) => {
  await page.goto(`${WEB}/login`);
  await page.getByLabel("Work email").fill("nobody@zoikogroup.com");
  await page.getByLabel("Password", { exact: true }).fill("wrong-password-1");
  await page.getByRole("button", { name: /^log in$/i }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Invalid email or password. Zoiko staff use the Zoiko staff option above." })).toBeVisible();
  await shot(page, "signin-customer-failed-staff-domain");
});

test("Zoiko staff: the 'Why can't I approve?' panel lists each rule (two active administrators seeded)", async ({ page, context }) => {
  await loginAs(context, "platform-admin@zoikolocal.com");
  await page.goto(`${WEB}/super-admin/zoiko-staff`);
  const panel = page.getByTestId("approval-readiness");
  await expect(panel.getByRole("heading", { name: "Why can't I approve?" })).toBeVisible();
  await expect(page.getByTestId("readiness-owner_email_configured")).toHaveAttribute("data-ok", "false");
  await expect(page.getByTestId("readiness-only_platform_administrator")).toHaveAttribute("data-ok", "false");
  await expect(page.getByTestId("readiness-only_platform_administrator")).toContainText("Another active Platform Administrator exists");
  await shot(page, "why-cant-i-approve");
  await page.goto(`${WEB}/super-admin/platform-roles`);
  await expect(page.getByTestId("approval-readiness")).toBeVisible();
});
