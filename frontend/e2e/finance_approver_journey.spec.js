// Item 308 (30 Dec 2026): the Finance Approver's whole job, from the sign-in form to the audit log, and the refusal of their own
// record. Item 312: a logo uploaded in Settings. LOCAL throw-away backend only (see README.md). Made-up data only.
import { expect, test } from "@playwright/test";
import { deflateSync, crc32 } from "node:zlib";
import { API_URL, PASSWORD, WEB, api, loginAs } from "./helpers.js";

test.describe.configure({ mode: "serial" });
const ORG = "org-admin@zoikolocal.com", FA = "finance@zoikolocal.com", SECOND = "billing@zoikolocal.com";
const REASON = "Checked against the order", stamp = Date.now().toString().slice(-6);

/** A small blue rectangle in the middle of a large white PNG. */
function png(width = 400, height = 400) {
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type), data]), out = Buffer.alloc(8 + body.length);
    out.writeUInt32BE(data.length, 0); body.copy(out, 4); out.writeUInt32BE(crc32(body) >>> 0, 4 + body.length);
    return out;
  };
  const head = Buffer.alloc(13); head.writeUInt32BE(width, 0); head.writeUInt32BE(height, 4); head.set([8, 2, 0, 0, 0], 8);
  const rows = Buffer.alloc(height * (1 + width * 3), 255);
  for (let y = 0; y < height; y += 1) {
    rows[y * (1 + width * 3)] = 0;
    if (y > 160 && y < 240) for (let x = 100; x < 300; x += 1) rows.set([29, 78, 216], y * (1 + width * 3) + 1 + x * 3);
  }
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", head), chunk("IDAT", deflateSync(rows)), chunk("IEND", Buffer.alloc(0))]);
}

async function person(browser, email) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const s = await loginAs(ctx, email);
  return { ctx, id: s.user.id, call: (method, path, data) => api(ctx, s.access_token, method, `${API_URL}${path}`, data) };
}

test("the Org Admin asks, the Finance Approver signs in, reads the card, approves with a reason, and the audit row names both", async ({ browser }) => {
  test.setTimeout(100_000);
  const admin = await person(browser, ORG);
  const customers = await admin.call("GET", "/billing/customers?limit=5");
  const made = await admin.call("POST", "/billing/credit-notes", { customer_id: customers.body.items[0].id, credit_note_type: "adjustment", reason: `Refund ${stamp}`,
    subtotal: "42.00", tax_amount: "0", total_amount: "42.00", currency: "GBP", issue_date: new Date().toISOString().slice(0, 10) });
  expect([200, 201], JSON.stringify(made.body)).toContain(made.status);
  const cn = made.body;

  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  await page.goto(`${WEB}/login`);
  await page.locator("#email").fill(FA);
  await page.locator("#password").fill(PASSWORD);
  await page.keyboard.press("Enter");
  await page.waitForURL(/\/billing\/my-work/, { timeout: 30_000 });
  await expect(page.getByRole("heading", { level: 1, name: "My work" })).toBeVisible();
  await expect(page).toHaveTitle(/^\(\d+\) My work/);

  const card = page.getByTestId(`approval-credit_note:${cn.id}`);
  await expect(card).toContainText(cn.credit_note_number);
  await expect(card).toContainText("£42.00");
  await expect(card).toContainText(`Refund ${stamp}`);
  await expect(card).toContainText(/Asked by Olive Admin/);
  await expect(card.getByTestId("limit-line")).toContainText("£42.00");
  await expect(card.getByTestId("advice")).toContainText("Check this");
  await expect(card.getByTestId("advice")).toContainText("very short");
  const badge = async () => Number((await page.title()).match(/^\((\d+)\)/)?.[1] || 0);
  const before = await badge();

  await card.getByRole("button", { name: /^Approve/ }).click();
  const dialog = page.getByRole("dialog", { name: /^Approve: / });
  await expect(dialog.getByRole("button", { name: "Approve", exact: true })).toBeDisabled();      // nothing is approved without a reason
  await expect(dialog.getByLabel(/Reason/)).toHaveValue("");                                         // and none is filled in
  await dialog.getByLabel(/Reason/).fill(REASON);
  await dialog.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByTestId("work-decided")).toContainText(cn.credit_note_number, { timeout: 15_000 });
  await expect(card).toHaveCount(0);
  await expect.poll(badge).toBe(before - 1);                                                        // the count follows at once

  const log = await admin.call("GET", `/billing/audit-logs?entity_type=CreditNote&entity_id=${cn.id}&action=approve`);
  const rows = (log.body.items || log.body.logs || log.body).filter((r) => String(r.action).toLowerCase() === "approve");
  expect(rows).toHaveLength(1);
  const fa = await person(browser, FA);
  expect(rows[0].actor_id).toBe(fa.id);
  expect(rows[0].new_values).toEqual({ requested_by: admin.id, approved_by: fa.id, reason: REASON });
  for (const c of [ctx, admin.ctx, fa.ctx]) await c.close();
});

test("the Finance Approver cannot approve their own number-check record", async ({ browser }) => {
  test.setTimeout(100_000);
  const admin = await person(browser, ORG), fa = await person(browser, FA);
  const users = await admin.call("GET", `/api/auth/admin/users?search=${encodeURIComponent(SECOND)}`);
  const second = (users.body.items || users.body.users || users.body).find((u) => u.email === SECOND);
  // A second Finance Approver for this test only: with one, the record itself is refused, because nobody could approve it.
  expect((await admin.call("PUT", `/api/auth/admin/users/${second.id}`, { role: "finance_approver" })).status).toBe(200);
  try {
    const regs = await admin.call("GET", "/api/v1/tax/registrations");
    const reg = (regs.body.items || regs.body).find((r) => r.status === "ACTIVE" && r.check_state !== "pending");
    const token = (await loginAs(fa.ctx, FA)).access_token;
    const sent = await fa.ctx.request.post(`${API_URL}/api/v1/tax/registrations/${reg.id}/number-check`, { headers: { authorization: `Bearer ${token}` },
      multipart: { checked_on: "2026-12-29", result: "valid", name: "Zoiko Local Demo Ltd", file: { name: "check.png", mimeType: "image/png", buffer: png(40, 40) } } });
    expect(sent.status(), await sent.text()).toBe(200);

    const page = await fa.ctx.newPage();
    await page.goto(`${WEB}/billing/approvals?tab=mine`);
    await expect(page.getByTestId("tab-mine")).toContainText(/[1-9]/);                                   // shown now, because it is not 0
    const row = page.getByTestId(`approval-registration:${reg.id}`);
    await expect(row).toBeVisible();
    await row.getByRole("button", { name: /^Review / }).click();
    const drawer = page.getByTestId("review-drawer");
    await expect(drawer.getByRole("button", { name: /^Approve/ })).toBeDisabled();
    await expect(drawer.getByRole("button", { name: /^Reject/ })).toBeDisabled();
    await expect(drawer).toContainText(/You (requested|recorded|asked)/);                             // and says why
    const forced = await fa.call("POST", `/api/v1/approvals/registration/${reg.id}/approve`, { reason: REASON });
    expect(forced.status).toBe(403);
    const together = await fa.call("POST", "/api/v1/approvals/approve-together", { reason: REASON, items: [{ type: "registration", id: String(reg.id) }] });
    expect(together.body?.approved || 0).toBe(0);
    const still = await admin.call("GET", "/api/v1/tax/registrations");
    expect((still.body.items || still.body).find((r) => r.id === reg.id).check_state).toBe("pending");
    // The other Finance Approver may decide it. Rejected, so the registration is as it was and the spec can run again.
    const again = await person(browser, SECOND);                                                      // signs in only now: a changed role ends a session
    const other = await again.call("POST", `/api/v1/approvals/registration/${reg.id}/reject`, { reason: "End of the local test run" });
    expect(other.status, JSON.stringify(other.body)).toBe(200);
    await again.ctx.close();
  } finally {
    await admin.call("PUT", `/api/auth/admin/users/${second.id}`, { role: "billing_admin" });
    for (const p of [admin, fa]) await p.ctx.close();
  }
});

test("the Org Admin uploads a logo, sees it trimmed, and can remove it (item 312)", async ({ browser }) => {
  test.setTimeout(100_000);
  const { ctx } = await person(browser, ORG);
  const page = await ctx.newPage();
  await page.goto(`${WEB}/billing/settings`);
  const box = page.getByTestId("logo-company");
  await box.scrollIntoViewIfNeeded({ timeout: 30_000 });
  await box.locator("input[type=file]").setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: Buffer.from("MZ this is a program") });
  await expect(box.getByRole("alert")).toContainText("Choose a PNG or JPG picture");
  await box.locator("input[type=file]").setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: png() });
  await expect(box.getByRole("status")).toContainText("cut off the empty space");
  const image = box.getByRole("img", { name: "Your logo" });
  await expect.poll(() => image.evaluate((i) => i.naturalWidth)).toBeLessThan(230);
  await expect.poll(() => image.evaluate((i) => i.naturalWidth)).toBeGreaterThan(190);
  if (process.env.TCC_SHOTS_DIR) for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await box.evaluate((e) => e.scrollIntoView({ block: "center" }));
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${process.env.TCC_SHOTS_DIR}/312-logo-${width}.png` });
  }
  await box.getByRole("button", { name: "Remove" }).click();
  await expect(box.getByLabel("Logo URL")).toHaveValue("");
  await ctx.close();
});
