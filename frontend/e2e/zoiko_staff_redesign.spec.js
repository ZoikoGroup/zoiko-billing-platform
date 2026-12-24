// Zoiko staff team page (24 Dec 2026 redesign): invite in the side panel -> a second Platform Administrator approves with MFA ->
// Copy invite link; then Deactivate with the confirmation dialog. Local only (see e2e/README.md): a throw-away SQLite database
// from reset-backend.sh, SMTP blank, synthetic accounts. Platform admin B is enrolled in MFA here, so run it on a fresh reset.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";

import { WEB, api, loginAs, runAxe, totp } from "./helpers.js";

const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/zoiko-staff-redesign/", import.meta.url));
const A = "platform-admin@zoikolocal.com", B = "platform-admin-b@zoikolocal.com";
const EMAIL = `nia.redesign.${Date.now()}@zoikogroup.com`;

async function shot(page, name, focus) {
  for (const [w, h, tag] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(300);
    if (focus) { await focus.scrollIntoViewIfNeeded(); await focus.evaluate((el) => el.scrollIntoView({ block: "start" })); await page.waitForTimeout(150); }
    await page.screenshot({ path: `${SHOTS}after-${name}-${tag}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
const serious = async (page) => (await runAxe(page)).filter((v) => v.impact === "serious" || v.impact === "critical");

test("invite in the side panel -> approve with MFA -> copy invite link -> deactivate with confirmation", async ({ browser }) => {
  // A asks.
  const actx = await browser.newContext();
  await loginAs(actx, A);
  const a = await actx.newPage();
  await a.goto(`${WEB}/super-admin/zoiko-staff`);
  await expect(a.getByRole("heading", { name: "Zoiko staff" })).toBeVisible();
  await expect(a.getByText("People who can manage the Zoiko Billing platform.")).toBeVisible();
  await expect(a.getByRole("table", { name: "Zoiko staff accounts" })).toBeVisible();
  await expect(a.getByRole("table", { name: "Zoiko staff accounts" }).getByText("You")).toBeVisible();
  expect(await serious(a)).toEqual([]);
  await shot(a, "list");

  await a.getByRole("button", { name: "Invite staff" }).click();
  const panel = a.getByRole("dialog", { name: "Invite staff" });
  await panel.getByLabel("First name").fill("Nia");
  await panel.getByLabel("Last name").fill("Redesign");
  await panel.getByLabel("Company email").fill(EMAIL);
  await panel.getByRole("checkbox", { name: "Tax Reviewer" }).check();
  await panel.getByRole("checkbox", { name: "Tax Publisher" }).check();
  await expect(panel.getByTestId("role-conflict")).toBeVisible();
  await expect(panel.getByRole("button", { name: "Request invitation" })).toBeDisabled();
  await panel.getByLabel(/Reason/).fill("Joins the compliance team");
  await shot(a, "invite-conflict");
  await panel.getByRole("checkbox", { name: "Tax Publisher" }).uncheck();
  await panel.getByRole("checkbox", { name: "Tax Reviewer" }).uncheck();
  await panel.getByRole("checkbox", { name: "Auditor" }).check();
  expect(await serious(a)).toEqual([]);
  await shot(a, "invite-panel");
  await panel.getByRole("button", { name: "Request invitation" }).click();
  await expect(a.getByRole("status").filter({ hasText: "Invitation requested." })).toBeVisible();
  const mine = a.locator(`[data-invite-row]`).filter({ hasText: EMAIL });
  await expect(mine).toContainText("Waiting for approval");
  await expect(mine.getByRole("button", { name: `Approve invitation for ${EMAIL}` })).toHaveCount(0);      // maker != checker
  await shot(a, "invitations-pending", a.getByRole("heading", { name: "Invitations" }));

  // B approves with an authenticator code.
  const bctx = await browser.newContext();
  const bsession = await loginAs(bctx, B);
  const start = await api(bctx, bsession.access_token, "POST", "/api/auth/mfa/setup/start");
  expect(start.status, "fresh reset: B is not enrolled yet").toBe(200);
  expect((await api(bctx, bsession.access_token, "POST", "/api/auth/mfa/setup/verify", { code: totp(start.body.secret) })).status).toBe(200);
  const b = await bctx.newPage();
  await b.goto(`${WEB}/super-admin/zoiko-staff`);
  await b.getByRole("button", { name: `Approve invitation for ${EMAIL}` }).click();
  const prompt = b.getByRole("dialog", { name: "Confirm with MFA" });
  await prompt.getByLabel(/Authenticator code/).fill(totp(start.body.secret, 1));
  await prompt.getByRole("button", { name: "Confirm" }).click();
  await expect(b.getByRole("status").filter({ hasText: /^Approved/ })).toBeVisible();

  // Copy invite link from the Approved tab.
  await b.getByRole("tab", { name: /^Approved/ }).click();
  await b.getByRole("button", { name: `Copy invite link for ${EMAIL}` }).click();
  const link = b.getByRole("dialog", { name: "Invitation link" });
  await expect(link.getByLabel("Link to send")).toHaveValue(/accept-invite\?token=/);
  await shot(b, "copy-invite-link");
  await link.getByRole("button", { name: "Done" }).click();
  await shot(b, "invitations-approved", b.getByRole("heading", { name: "Invitations" }));
  await b.getByRole("button", { name: `Copy invite link for ${EMAIL}` }).click();
  await link.getByRole("button", { name: "Done" }).click();
  await bctx.close();

  // A deactivates the new account with the confirmation dialog.
  await a.reload();
  const table = a.getByRole("table", { name: "Zoiko staff accounts" });
  await expect(table.getByText(EMAIL)).toBeVisible();
  await a.getByRole("button", { name: `Actions for ${EMAIL}` }).click();
  await shot(a, "row-menu");
  await a.getByRole("menuitem", { name: "Deactivate" }).click();
  const confirm = a.getByRole("dialog", { name: "Deactivate Nia Redesign?" });
  await confirm.getByLabel(/Reason/).fill("short");
  await expect(confirm.getByRole("button", { name: "Deactivate account" })).toBeDisabled();
  await confirm.getByLabel(/Reason/).fill("Test account for the redesign check");
  await expect(confirm.getByRole("button", { name: "Deactivate account" })).toBeEnabled();
  await a.waitForTimeout(500);                                       // the dialog's open animation has finished
  expect(await serious(a)).toEqual([]);
  await shot(a, "deactivate-dialog");
  await confirm.getByRole("button", { name: "Deactivate account" }).click();
  await expect(a.getByRole("status").filter({ hasText: "Account deactivated." })).toBeVisible();
  await expect(table.getByText(EMAIL)).toHaveCount(0);
  const gone = a.getByTestId("deactivated-staff");
  await gone.locator("summary").click();
  await expect(gone.getByText(EMAIL)).toBeVisible();
  await shot(a, "deactivated-section", gone);
  await actx.close();
});
