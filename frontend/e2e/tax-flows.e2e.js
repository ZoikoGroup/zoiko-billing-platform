// R3-20 scenarios 1 and 2 (Org Admin set-up, Tenant Tax Approver decision with a real MFA step-up).
// Runs against the throw-away seeded backend (see e2e/README.md). Order matters: the tests share state.
import { expect, test } from "@playwright/test";
import { WEB, api, loginAs, totp } from "./helpers.js";

test.describe.configure({ mode: "serial" });

const ENTITY_CODE = "E2E-DE";
const heading = (page, name) => page.getByRole("heading", { name }).first();

test("1. Org Admin adds a legal entity, a registration and sees the activation request", async ({ browser }) => {
  const ctx = await browser.newContext();
  await loginAs(ctx, "org-admin@zoikolocal.com");
  const page = await ctx.newPage();

  // legal entity
  await page.goto("/billing/tax/governance/entities");
  await expect(heading(page, "Legal entities")).toBeVisible();
  await page.getByRole("button", { name: "Add entity" }).click();
  const entityDialog = page.getByRole("dialog", { name: "Add a seller entity" });
  await entityDialog.getByLabel("Entity code").fill(ENTITY_CODE);
  await entityDialog.getByLabel("Legal name").fill("E2E Demo GmbH");
  // the country is a searchable picker (f632a569): type to search, then choose the name from the list
  await entityDialog.getByRole("combobox", { name: "Country" }).fill("Germany");
  await page.getByRole("option", { name: /Germany/ }).first().click();
  await entityDialog.getByRole("button", { name: "Check and add" }).click();
  await page.getByRole("dialog", { name: "Check the new company" }).getByRole("button", { name: "Add entity" }).click();
  await expect(page.getByText(`${ENTITY_CODE} — E2E Demo GmbH`)).toBeVisible();

  // registration
  await page.goto("/billing/tax/governance/registrations");
  await expect(heading(page, "Registrations and legal bases")).toBeVisible();
  await page.getByRole("button", { name: "Add registration" }).click();
  const regDialog = page.getByRole("dialog", { name: "Add a registration" });
  await regDialog.getByLabel("Seller entity").selectOption({ label: `${ENTITY_CODE} — E2E Demo GmbH` });
  await regDialog.getByLabel("Country").selectOption({ label: "Germany" });          // a country list (was a jurisdiction list)
  await regDialog.getByLabel("Tax type").selectOption({ index: 1 });
  await regDialog.getByLabel("Registration number").fill("DE123456789");
  await regDialog.getByLabel("Valid from").fill("2026-01-01");
  await regDialog.getByRole("button", { name: "Add registration" }).click();
  await expect(page.getByText("••••6789")).toBeVisible();

  // activation request: the seeded GB request is waiting; a market the platform has not published offers no mode
  await page.goto("/billing/tax/governance/activations");
  await expect(page.getByText("Waiting for Zoiko tax approval")).toBeVisible();
  await page.getByRole("button", { name: "Propose activation" }).click();
  const actDialog = page.getByRole("dialog", { name: "Propose an activation" });
  await actDialog.getByLabel("Seller entity").selectOption({ label: `${ENTITY_CODE} — E2E Demo GmbH` });
  await actDialog.getByLabel("Jurisdiction").selectOption({ label: "DE — Germany" });
  await actDialog.getByLabel("Transaction class").selectOption({ index: 1 });
  // fail closed: no published market for DE means there is no mode to choose, so it cannot be proposed
  await expect(actDialog.getByLabel("Mode").locator("option")).toHaveCount(1);
  await expect(actDialog.getByText("Empty means the platform doesn't offer calculation for this market yet.")).toBeVisible();
  await ctx.close();
});

test("2. Tenant Tax Approver: MFA enrolment is demanded, then a real step-up prompt, then the decision", async ({ browser }) => {
  const ctx = await browser.newContext();
  const session = await loginAs(ctx, "tenant-tax-approver@zoikolocal.com");
  const page = await ctx.newPage();
  await page.goto("/super-admin/tax-approvals");
  await expect(heading(page, "Tenant approvals")).toBeVisible();
  const card = page.getByRole("listitem").filter({ hasText: "Legal basis #1" });
  await expect(card).toBeVisible();

  // no MFA yet: the step-up prompt appears, and a code is refused because the account has no authenticator
  await card.getByRole("button", { name: "Approve" }).click();
  const prompt = page.getByRole("dialog", { name: "Confirm with MFA" });
  await expect(prompt).toBeVisible();
  await prompt.getByLabel("Authenticator code").fill("123456");
  await prompt.getByRole("button", { name: "Confirm" }).click();
  await expect(prompt.getByText(/MFA is not enabled on this account/)).toBeVisible();
  await prompt.getByRole("button", { name: "Cancel" }).click();
  await expect(prompt).toBeHidden();
  await expect(card).toBeVisible();               // nothing was decided

  // enrol a real authenticator through the API (the same endpoints the MFA screen uses), computing TOTP codes locally
  const start = await api(ctx, session.access_token, "POST", "/api/auth/mfa/setup/start");
  expect(start.status).toBe(200);
  const secret = start.body.secret;
  const verify = await api(ctx, session.access_token, "POST", "/api/auth/mfa/setup/verify", { code: totp(secret) });
  expect(verify.status).toBe(200);

  await page.reload();
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Approve" }).click();
  await expect(prompt).toBeVisible();
  // a wrong code is refused and the prompt stays
  await prompt.getByLabel("Authenticator code").fill("000000");
  await prompt.getByRole("button", { name: "Confirm" }).click();
  await expect(prompt).toBeVisible();
  // the enrolment code was used a moment ago: use the next 30 s step, accepted by the server's +/-1 step window
  await prompt.getByLabel("Authenticator code").fill(totp(secret, 1));
  await prompt.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByText(/Approved legal basis #1/)).toBeVisible();

  // the regime change and the activation stay refused: no published market, so no approved activation (fail closed)
  const activation = page.getByRole("listitem").filter({ hasText: "Activation #1" });
  await activation.getByRole("button", { name: "Approve" }).click();
  await expect(prompt).toBeVisible();
  await page.waitForTimeout(31_000);              // the server refuses a code from a step it already accepted (replay)
  await prompt.getByLabel("Authenticator code").fill(totp(secret, 1));
  await prompt.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByText(/the platform has not made this market available/)).toBeVisible();
  await ctx.close();
});

test("3. Billing Admin issues a governed invoice and a governed credit note", async ({ browser }) => {
  const ctx = await browser.newContext();
  await loginAs(ctx, "billing@zoikolocal.com");
  const page = await ctx.newPage();

  // a governed draft with a valid tax quote: Finalize issues it and the tax is locked
  await page.goto("/billing/invoices/4");
  await expect(page.getByRole("region", { name: /Governed tax/ })).toBeVisible();
  await page.getByRole("button", { name: "Finalize" }).first().click();
  await page.getByRole("dialog", { name: "Issue this invoice?" }).getByRole("button", { name: "Issue invoice" }).click();   // confirmation added later
  await expect(page.getByText("Sent", { exact: true }).first()).toBeVisible();          // issued
  await expect(page.getByRole("button", { name: "Finalize" })).toHaveCount(0);

  // governed credit note on the invoice just issued (its committed tax snapshot): preview, then confirm
  await page.reload();
  await page.getByRole("button", { name: "Create governed credit note" }).click();
  const dialog = page.getByRole("dialog", { name: "Create governed credit note" });
  await dialog.getByLabel("Reason").fill("E2E: goodwill credit");
  await dialog.getByRole("button", { name: "Preview credit" }).click();
  await expect(dialog.getByRole("heading", { name: "Preview: what will be reversed" })).toBeVisible();
  await dialog.getByRole("button", { name: "Confirm credit note" }).click();
  await expect(dialog.getByText(/credit note/i).first()).toBeVisible();
  await expect(dialog.getByRole("alert")).toHaveCount(0);
  await ctx.close();
});

test("4. An invoice blocked by a missing fact appears in Exceptions", async ({ browser }) => {
  const ctx = await browser.newContext();
  await loginAs(ctx, "billing@zoikolocal.com");
  const page = await ctx.newPage();
  await page.goto("/billing/invoices/5");                      // DEMO-NOFACT-0001: no tax quote, customer has no tax address
  await page.getByRole("button", { name: "Finalize" }).first().click();
  await expect(page.getByText(/NOT_DETERMINED/).first()).toBeVisible();   // issuing is refused (fail closed, never 0%)

  await page.goto("/billing/tax/exceptions");
  const table = page.getByRole("table", { name: "Blocked governed draft invoices" });
  const row = table.getByRole("row").filter({ hasText: "DEMO-NOFACT-0001" });
  await expect(row).toBeVisible();
  await expect(row.getByText(/NOT_DETERMINED/)).toBeVisible();
  await expect(row.getByText("Billing admin").first()).toBeVisible();
  await expect(table.getByRole("row").filter({ hasText: "DEMO-GBP-0002" })).toHaveCount(0);   // issued in scenario 3
  await ctx.close();
});
