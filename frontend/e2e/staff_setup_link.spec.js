// Copy setup link (24 Dec 2026): a Platform Administrator creates a one-time password setup link for another staff account
// on /super-admin/zoiko-staff. Local only (see e2e/README.md); the link is a throw-away token on the local SQLite database.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";

import { WEB, loginAs, runAxe } from "./helpers.js";

const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/staff-setup-link/", import.meta.url));
const SEND_PRIVATELY = "Send this link privately (not in a group). It works once and expires in 24 hours.";

test("Copy password setup link: shown once with the private-sending warning; never for your own account", async ({ page, context }) => {
  await loginAs(context, "platform-admin@zoikolocal.com");
  await page.goto(`${WEB}/super-admin/zoiko-staff`);
  const accounts = page.getByRole("region", { name: "Zoiko staff accounts" });
  await expect(accounts.getByRole("heading", { name: "Staff accounts" })).toBeVisible();
  await expect(accounts.getByRole("button", { name: "Copy password setup link for platform-admin@zoikolocal.com" })).toHaveCount(0);
  const button = accounts.getByRole("button", { name: /^Copy password setup link for / }).first();
  await button.click();
  const dialog = page.getByRole("dialog", { name: "Password setup link" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByTestId("setup-link-warning")).toHaveText(SEND_PRIVATELY);
  await expect(dialog.getByLabel("Setup link")).toHaveValue(/reset-password\?token=/);
  expect((await runAxe(page)).filter((v) => v.impact === "serious" || v.impact === "critical")).toEqual([]);
  for (const [w, h, tag] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${SHOTS}copy-setup-link-${tag}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(page.getByRole("dialog", { name: "Password setup link" })).toHaveCount(0);
});
