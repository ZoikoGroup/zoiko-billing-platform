// Email templates page (24 Dec 2026): a Platform Administrator sees every ZB-* template, the past due notice Off by default,
// security templates locked on, and switches a template off with a reason. Local only (see e2e/README.md); local SQLite.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";

import { WEB, loginAs, runAxe } from "./helpers.js";

const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/email-templates/", import.meta.url));
const PAST_DUE_NOTE = "Sent to your tenants' customers. Turn on only after tenants agree.";

const shoot = async (page, name) => {
  for (const [w, h, tag] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${SHOTS}${name}-${tag}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
};

test("Email templates: list, locked security emails, past due Off by default, switch with a reason", async ({ page, context }) => {
  await loginAs(context, "platform-admin@zoikolocal.com");
  await page.goto(`${WEB}/super-admin/email-templates`);
  await expect(page.getByRole("heading", { name: "Email templates", level: 1 })).toBeVisible();
  await expect(page.getByTestId("template-row-ZB-SEC-003").first()).toBeVisible();
  expect((await runAxe(page)).filter((v) => v.impact === "serious" || v.impact === "critical")).toEqual([]);
  await shoot(page, "list");

  await page.getByLabel("Search templates").fill("ZB-INV-013");
  await expect(page.getByText(PAST_DUE_NOTE).first()).toBeVisible();
  await shoot(page, "past-due-off");

  await page.getByLabel("Search templates").fill("ZB-SEC");
  await expect(page.getByTestId("always-on-ZB-SEC-003").first()).toContainText("Security emails are always on");

  await page.getByLabel("Search templates").fill("ZB-COM-003");
  await page.getByRole("switch", { name: /ZB-COM-003 on, turn off/ }).first().click();
  const dialog = page.getByRole("dialog", { name: "Turn off ZB-COM-003?" });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel(/Reason/).fill("Copy is being reviewed by billing");
  expect((await runAxe(page)).filter((v) => v.impact === "serious" || v.impact === "critical")).toEqual([]);
  await shoot(page, "switch-dialog");
  await dialog.getByRole("button", { name: "Turn off" }).click();
  await expect(page.getByText("ZB-COM-003 is now off.")).toBeVisible();

  await page.getByRole("button", { name: "Preview ZB-COM-003" }).first().click();
  await expect(page.getByTitle("Preview of ZB-COM-003")).toBeVisible();
  await shoot(page, "preview");
  await page.getByRole("button", { name: "Close" }).last().click();

  // put it back so later local runs start from the default
  await page.getByRole("switch", { name: /ZB-COM-003 off, turn on/ }).first().click();
  await page.getByRole("dialog").getByLabel(/Reason/).fill("Review finished, turning back on");
  await page.getByRole("dialog").getByRole("button", { name: "Turn on" }).click();
  await expect(page.getByText("ZB-COM-003 is now on.")).toBeVisible();
});
