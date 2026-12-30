// Smart tax and go-live round, items 340 to 345 (30 Dec 2026): the screens in light and dark, at 1440 and 390, and the journeys.
// LOCAL throw-away backend only (see README.md). TCC_SHOTS=before|after picks the folder.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs, runAxe } from "./helpers.js";

const PHASE = process.env.TCC_SHOTS || "after";
const NEW = PHASE === "after";
const SHOTS = process.env.TCC_SHOTS_DIR || fileURLToPath(new URL(`../../docs/ux/screenshots/go-live-round/${PHASE}/`, import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const ORG = "org-admin@zoikolocal.com", STAFF = "release-signatory@zoikolocal.com";
const GOV = "/billing/tax/governance";
const DRAFT = process.env.E2E_DRAFT || "11", HELD = process.env.E2E_HELD || "12";

const click = (name) => async (p) => { await p.getByRole("button", { name }).first().click(); };
const show = (what) => async (p) => { const el = what(p).first(); await el.waitFor(); await el.evaluate((e) => e.scrollIntoView({ block: "center" })); };
// name, address, who, what to do first, and the new part (its contrast is measured; the rest of the page is older work)
const VIEWS = [
  { name: "340-company-page", path: `${GOV}/entities`, who: ORG, part: "[data-testid=ready-to-invoice]", open: NEW ? show((p) => p.getByTestId("ready-to-invoice")) : null },
  { name: "340-org-admin-home", path: "/organization-admin/dashboard", who: ORG, part: "[data-testid=ready-to-invoice]", open: NEW ? show((p) => p.getByTestId("ready-to-invoice")) : null },
  { name: "341-record-a-check", path: `${GOV}/registrations`, who: ORG, open: click(/Record a (new )?check/), part: "[role=dialog]" },
  { name: "343-tax-before-issue", path: `/billing/invoices/${DRAFT}`, who: ORG, open: click(/^Finalize$/), part: NEW ? "[data-testid=tax-before-issue]" : null },
  { name: "343-held-before-issue", path: `/billing/invoices/${HELD}`, who: ORG, open: click(/^Finalize$/), part: NEW ? "[data-testid=tax-before-issue]" : null },
  { name: "344-dry-run", path: `${GOV}/regime?entity=4`, who: ORG, open: async (p) => { await click(/Run a dry run/)(p); await show((x) => x.getByTestId("dry-run"))(p); }, part: NEW ? "main li[data-testid^=ready-], [data-testid=dry-run]" : null },
  { name: "345-pilot-readiness", path: "/super-admin/pilot-readiness?country=UK", who: STAFF, open: show((p) => NEW ? p.getByTestId("pilot-logos") : p.getByRole("heading", { name: /^Pilot organizations/ })), part: "[data-testid=pilot-logos]" },
];

for (const view of VIEWS) {
  test(`shots ${view.name}`, async ({ browser }) => {
    test.setTimeout(110_000);
    const problems = [];
    for (const theme of ["light", "dark"]) for (const width of [1440, 390]) {
      const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 }, reducedMotion: "reduce" });
      await loginAs(ctx, view.who);
      await ctx.addInitScript((dark) => localStorage.setItem("zoiko-billing-dark-mode", String(dark)), theme === "dark");
      const page = await ctx.newPage();
      await page.goto(`${WEB}${view.path}`);
      await page.locator("h1, h2").first().waitFor({ timeout: 25_000 });
      await page.waitForLoadState("networkidle", { timeout: 4_000 }).catch(() => {});
      if (view.open) await view.open(page);
      await page.waitForTimeout(700);
      if (NEW && view.part) {
        for (const v of await runAxe(page, { include: view.part })) problems.push(`${theme} ${width}: ${v.id} ${v.nodes.map((n) => `${n.target} ${n.why}`).join(" | ")}`);
        const over = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
        if (over) problems.push(`${theme} ${width}: the page scrolls sideways`);
      }
      await page.screenshot({ path: `${SHOTS}/${view.name}-${theme}-${width}.png` });
      await ctx.close();
    }
    expect(problems).toEqual([]);
  });
}

// ── the journeys ────────────────────────────────────────────────────────────────────────────────────────────────
const FA = "finance@zoikolocal.com";
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
const LOGO = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAPAAAABQBAMAAADVZ+VPAAAAMFBMVEUdTtj///////8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSl94iAAAAEHRSTlP//wAAAAAAAAAAAAAAAAAADwvvhgAAAKhJREFUeNrt2sENwyAMhWHH6gLdALH/TJU3aCdwcgCFLtBnNfl94fjJ2GAhsXWrCTdgUTzGkqEj+1fGStdeC5a6U3YzsxDXNyac6sbKCYe8paP2HKdezdqMo4ANhgQwMDAwMDAwsO61eMbzZ9L+ocbAwMDAfz4k3mw1MDAwMDAwMPCl4FbAttKM/S7qaq5WUGLzis4+0aZPeMCulfu6QKTy+Aey8clIFQcZvxXYN1AhWQAAAABJRU5ErkJggg==", "base64");
const today = () => new Date().toISOString().slice(0, 10);

async function each(browser, who, name, work) {
  for (const theme of ["light", "dark"]) for (const width of [1440, 390]) {
    const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 }, reducedMotion: "reduce" });
    await loginAs(ctx, who);
    await ctx.addInitScript((dark) => localStorage.setItem("zoiko-billing-dark-mode", String(dark)), theme === "dark");
    const page = await ctx.newPage();
    const part = await work(page);
    await page.waitForTimeout(500);
    if (NEW && part) expect(await runAxe(page, { include: part }), `${name} ${theme} ${width}`).toEqual([]);
    await page.screenshot({ path: `${SHOTS}/${name}-${theme}-${width}.png` });
    await ctx.close();
  }
}
/** Records a check the way the form sends it, so that a request waits for the Finance Approver. */
async function record(browser, name, address) {
  const ctx = await browser.newContext();
  const { access_token } = await loginAs(ctx, ORG);
  const r = await ctx.request.post(`${WEB}/api/v1/tax/registrations/1/number-check`, { headers: { authorization: `Bearer ${access_token}` },
    multipart: { checked_on: today(), result: "valid", name, address, file: { name: "hmrc.png", mimeType: "image/png", buffer: PNG } } });
  expect(r.status(), await r.text()).toBe(200);
  await ctx.close();
}
async function openApproval(page) {
  await page.goto(`${WEB}/billing/approvals?tab=all`);
  await page.getByTestId("approval-registration:1").getByRole("button", { name: /^Review / }).click();
  await page.getByTestId("review-drawer").getByRole("button", { name: /^Approve / }).click();
  await page.getByRole("dialog", { name: /^Approve: / }).waitFor();
}
async function approve(browser) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await loginAs(ctx, FA);
  const page = await ctx.newPage();
  await openApproval(page);
  const dialog = page.getByRole("dialog", { name: /^Approve: / });
  if (NEW) await dialog.getByRole("button", { name: "Use this reason" }).click(); else await dialog.getByLabel(/^Reason/).fill("Checked against the screenshot from HMRC");
  await dialog.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByRole("dialog", { name: /^Approve: / })).toHaveCount(0);
  await ctx.close();
}

test("journey: a check is approved with a suggested reason, then the address HMRC shows is offered", async ({ browser }) => {
  test.setTimeout(170_000);
  await record(browser, "ZOIKO LOCAL DEMO LTD", "1 Example Street, London, SW1A 1AA");
  await each(browser, FA, "341-approve-the-check", async (page) => { await openApproval(page); if (NEW) await page.getByTestId("suggested-reason").waitFor(); return "[data-testid=smart-reason]"; });
  await approve(browser);
  await record(browser, "ZOIKO LOCAL DEMO LTD", "5 Sample Road, Leeds, LS1 4AP");
  await approve(browser);
  if (NEW) await each(browser, ORG, "342-address-offer", async (page) => {
    await page.goto(`${WEB}${GOV}/entities`);
    await show((p) => p.getByTestId("checked-address-1"))(page);
    return "[data-testid=checked-address-1]";
  });
  await each(browser, ORG, "342-address-differs", async (page) => {
    await page.goto(`${WEB}${GOV}/entities`);
    await page.getByText("PRIMARY —").first().waitFor();
    if (!NEW) return null;
    await page.getByTestId("checked-address-1").getByRole("button", { name: /Use this address/ }).click();
    await page.getByRole("dialog").waitFor();
    return "[role=dialog]";
  });
});

test("the logo: saved, but its public address does not answer", async ({ browser }) => {
  test.setTimeout(110_000);
  await each(browser, ORG, "345-logo-does-not-load", async (page) => {
    await page.route("**/api/v1/public/logos/**", (r) => r.abort());
    await page.goto(`${WEB}/billing/settings`);
    const field = page.getByTestId("logo-company");
    await field.waitFor();
    await field.locator("input[type=file]").setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: LOGO });
    await field.getByRole("status").or(field.getByRole("alert")).first().waitFor();
    if (NEW) await expect(field.getByRole("alert")).toHaveText("Saved, but the picture can't be shown right now. Tell Zoiko support.");
    await field.evaluate((e) => e.scrollIntoView({ block: "center" }));
    return "[data-testid=logo-company]";
  });
});
