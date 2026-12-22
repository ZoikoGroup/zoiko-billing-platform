// Separate Zoiko staff identity (22 Dec 2026). LOCAL throw-away backend only (see e2e/README.md): needs post_release_fixture.py,
// which creates dual@zoikolocal.com as BOTH a customer Org Admin and a Zoiko staff Auditor with different passwords.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { PASSWORD, WEB, runAxe } from "./helpers.js";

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

test("the customer page has a Zoiko staff sign-in link; the staff page and its forgot-password page pass axe", async ({ page }) => {
  await page.goto(`${WEB}/login`);
  await page.getByRole("link", { name: "Zoiko staff sign-in" }).click();
  await expect(page).toHaveURL(/\/super-admin\/login$/);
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
