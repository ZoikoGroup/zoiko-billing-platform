// Held platform-role changes (24 Dec 2026): granting a sensitive role waits for a DIFFERENT Platform Administrator.
// A proposes Security Operator for a colleague -> "Change sent for approval" + "Pending approval" on Platform Roles and Zoiko staff,
// listed under "Who can approve"; A (the proposer) can only withdraw; B approves with MFA from Zoiko staff's row menu and the role
// applies. Local only (see e2e/README.md): synthetic accounts on local SQLite, SMTP blank. B is enrolled in MFA here, so run it on
// a fresh reset.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";

import { WEB, api, loginAs, runAxe, totp } from "./helpers.js";

const SHOTS = fileURLToPath(new URL("../../docs/ux/screenshots/platform-role-approval/", import.meta.url));
const A = "platform-admin@zoikolocal.com", B = "platform-admin-b@zoikolocal.com", TARGET = "auditor@zoikolocal.com";

const shoot = async (page, name) => {
  for (const [w, h, tag] of [[1440, 900, "1440"], [390, 844, "390"]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${SHOTS}${name}-${tag}.png`, fullPage: tag === "390" });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
};
const serious = async (page) => (await runAxe(page)).filter((v) => v.impact === "serious" || v.impact === "critical");

test("a sensitive grant is held, shown as pending everywhere, and applied when another administrator approves", async ({ browser }) => {
  // A proposes.
  const actx = await browser.newContext();
  await loginAs(actx, A);
  const a = await actx.newPage();
  await a.goto(`${WEB}/super-admin/platform-roles`);
  await a.getByRole("button", { name: `Change platform role for ${TARGET}` }).click();
  const editor = a.getByRole("region", { name: `Platform roles for ${TARGET}` });
  await editor.getByRole("checkbox", { name: /^Security Operator/ }).check();
  await expect(editor.getByTestId("needs-approval-note")).toContainText("Adding Security Operator needs approval by another Platform Administrator.");
  await shoot(a, "editor-needs-approval");
  await editor.getByRole("button", { name: "Save platform roles" }).click();
  await expect(a.getByTestId("roles-toast")).toContainText("Change sent for approval —");
  await expect(a.getByTestId("roles-toast")).toContainText("can approve");
  const row = a.locator("tr[data-role-row]", { hasText: TARGET });
  await expect(row.getByTestId("pending-approval")).toContainText("Pending approval");
  await expect(row.getByTestId("pending-approval")).toContainText("Adds Security Operator");
  await expect(row).not.toContainText("Auditor, Security Operator");                   // not applied yet
  await expect(a.getByTestId("pending-role-changes")).toContainText(`Role change for ${TARGET} (Adds Security Operator): you proposed it;`);
  expect(await serious(a)).toEqual([]);
  await shoot(a, "sent-for-approval");

  // On Zoiko staff A sees the badge; as the proposer A can only withdraw.
  await a.goto(`${WEB}/super-admin/zoiko-staff`);
  const staffRow = a.locator("tr[data-staff-row]", { hasText: TARGET });
  await expect(staffRow.getByTestId("staff-pending-approval")).toBeVisible();
  await a.getByRole("button", { name: `Actions for ${TARGET}` }).click();
  await a.getByRole("menuitem", { name: "Review pending change" }).click();
  const mine = a.getByRole("dialog", { name: "Review pending change" });
  await expect(mine.getByText(/You proposed this change/)).toBeVisible();
  await expect(mine.getByRole("button", { name: "Approve change" })).toHaveCount(0);   // maker != checker
  await expect(mine.getByRole("button", { name: "Withdraw change" })).toBeVisible();
  await shoot(a, "review-as-proposer");
  await mine.getByRole("button", { name: "Cancel" }).click();

  // B approves with an authenticator code.
  const bctx = await browser.newContext();
  const bsession = await loginAs(bctx, B);
  const start = await api(bctx, bsession.access_token, "POST", "/api/auth/mfa/setup/start");
  expect(start.status, "fresh reset: B is not enrolled yet").toBe(200);
  expect((await api(bctx, bsession.access_token, "POST", "/api/auth/mfa/setup/verify", { code: totp(start.body.secret) })).status).toBe(200);
  const b = await bctx.newPage();
  await b.goto(`${WEB}/super-admin/zoiko-staff`);
  await b.getByRole("button", { name: `Actions for ${TARGET}` }).click();
  await b.getByRole("menuitem", { name: "Review pending change" }).click();
  const review = b.getByRole("dialog", { name: "Review pending change" });
  await expect(review.getByTestId("role-change-details")).toContainText("Security Operator");
  await expect(review.getByRole("button", { name: "Approve change" })).toBeEnabled();
  await b.waitForTimeout(400);
  expect(await serious(b)).toEqual([]);
  await shoot(b, "review-as-approver");
  await review.getByRole("button", { name: "Approve change" }).click();
  const prompt = b.getByRole("dialog", { name: "Confirm with MFA" });
  // isVisible() does not wait: wait for the prompt (it appears after the first try answers "step-up required").
  if (await prompt.waitFor({ state: "visible", timeout: 5000 }).then(() => true, () => false)) {
    await expect(prompt).toContainText("Approving a platform role change needs a fresh authenticator code.");
    await prompt.getByLabel(/Authenticator code/).fill(totp(start.body.secret, 1));
    await prompt.getByRole("button", { name: "Confirm" }).click();
  }
  await expect(b.getByRole("status").filter({ hasText: /^Approved:/ })).toBeVisible();
  await expect(b.locator("tr[data-staff-row]", { hasText: TARGET }).getByTestId("staff-pending-approval")).toHaveCount(0);
  await shoot(b, "approved");

  // Back on Platform Roles the role is held and the badge is gone.
  await a.goto(`${WEB}/super-admin/platform-roles`);
  const after = a.locator("tr[data-role-row]", { hasText: TARGET });
  await expect(after).toContainText("Security Operator");
  await expect(after.getByTestId("pending-approval")).toHaveCount(0);
  await actx.close();
  await bctx.close();
});
