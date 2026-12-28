// Platform Roles save (24 Dec 2026): after "Save platform roles" succeeds the editor closes, a toast confirms, the row
// shows the new roles and gets focus. While saving every control is disabled and the button reads "Saving…". On an error
// the editor stays open with the server's message. Local only (see e2e/README.md); synthetic accounts on local SQLite.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";

import { WEB, loginAs, runAxe } from "./helpers.js";

const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/platform-roles-save/", import.meta.url));
const TARGET = "auditor@zoikolocal.com";

const shoot = async (page, name) => {
  for (const [w, h, tag] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(250);
    await page.screenshot({ path: `${SHOTS}${name}-${tag}.png`, fullPage: tag === "390" });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
};

test("save closes the editor, confirms with a toast and refreshes the row; an error keeps the editor open", async ({ page, context }) => {
  await loginAs(context, "platform-admin@zoikolocal.com");
  await page.goto(`${WEB}/super-admin/platform-roles`);
  await page.getByRole("button", { name: `Change platform role for ${TARGET}` }).click();
  const editor = page.getByRole("region", { name: `Platform roles for ${TARGET}` });
  await expect(editor).toBeVisible();
  await editor.getByRole("checkbox", { name: /^Finance \(Read-Only\)/ }).check();

  // Hold the request for a moment so the saving state can be seen.
  let release;
  const held = new Promise((r) => { release = r; });
  await page.route("**/platform-roles", async (route) => { await held; await route.continue(); });
  await editor.getByRole("button", { name: "Save platform roles" }).click();
  await expect(editor.getByRole("button", { name: "Saving…" })).toBeDisabled();
  await expect(editor.getByRole("checkbox", { name: /^Auditor/ })).toBeDisabled();
  await expect(editor.getByLabel("Reason (kept in the audit log)")).toBeDisabled();
  await expect(editor.getByRole("button", { name: "Cancel" })).toBeDisabled();
  await shoot(page, "after-saving");
  const started = Date.now();
  const response = page.waitForResponse((r) => r.url().includes("/platform-roles") && r.request().method() === "PUT");
  release();
  expect((await response).status()).toBe(200);
  console.log(`PUT platform-roles answered in ${Date.now() - started} ms (browser, local)`);
  await page.unroute("**/platform-roles");

  await expect(page.getByTestId("roles-toast")).toHaveText(`Roles saved for ${TARGET}`);
  await expect(page.getByRole("region", { name: `Platform roles for ${TARGET}` })).toHaveCount(0);
  const row = page.locator(`tr[data-role-row]`, { hasText: TARGET });
  await expect(row).toContainText("Finance (Read-Only)");
  await expect(row.getByRole("button", { name: `Change platform role for ${TARGET}` })).toBeFocused();
  await expect(row.getByRole("button", { name: `Change platform role for ${TARGET}` })).toHaveText("Change role");
  expect((await runAxe(page)).filter((v) => v.impact === "serious" || v.impact === "critical")).toEqual([]);
  await shoot(page, "after-saved");

  // An error: the editor stays open with the server's message; the row keeps its roles.
  await row.getByRole("button", { name: `Change platform role for ${TARGET}` }).click();
  await editor.getByRole("checkbox", { name: /^Support Operator/ }).check();
  await page.route("**/platform-roles", (route) => route.fulfill({
    status: 409, contentType: "application/json",
    body: JSON.stringify({ success: false, error_code: "CONFLICT", message: "Someone else changed this person's roles. Reload and try again." }),
  }));
  await editor.getByRole("button", { name: "Save platform roles" }).click();
  await expect(editor.getByRole("alert")).toContainText("Someone else changed this person's roles");
  await expect(editor.getByRole("checkbox", { name: /^Support Operator/ })).toBeChecked();
  await expect(editor.getByRole("button", { name: "Save platform roles" })).toBeEnabled();
  await expect(row).not.toContainText("Support Operator");
  await shoot(page, "after-error");
  await page.unroute("**/platform-roles");
});
