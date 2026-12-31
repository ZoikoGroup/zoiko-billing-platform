// Item 380 (31 Dec 2026): the reason boxes that had no suggestion now offer one. It is put in the box only by a click, stays
// editable, and nothing is sent. Light and dark, 1440 and 390. LOCAL throw-away backend only (see README.md).
import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { WEB, loginAs, runAxe } from "./helpers.js";

const SHOTS = process.env.TCC_SHOTS_DIR || fileURLToPath(new URL("../test-results/reason-boxes/", import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const STAFF = process.env.E2E_STAFF || "platform-admin@zoikolocal.com";

const pickOrg = async (page, dialog) => {
  await dialog.getByLabel("Search organizations").fill("Demo");
  await dialog.getByRole("option").first().click();
};
const SCREENS = {
  "kill-switch": ["/super-admin/kill-switch", async (page) => page.getByRole("button", { name: /Disable charging|Re-enable charging/ }).first().click()],
  "support-access": ["/super-admin/support-access", async (page) => page.getByRole("button", { name: /Request (tenant )?(support )?access/i }).first().click(), pickOrg],
  "deactivate-user": ["/super-admin/users", async (page) => page.getByRole("button", { name: "Deactivate account" }).first().click()],
  classification: ["/super-admin/organizations/1", async (page) => page.getByRole("button", { name: "Change", exact: true }).first().click(),
    async (page, dialog) => dialog.getByRole("combobox").first().selectOption("sandbox")],
  lifecycle: ["/super-admin/organizations/1", async (page) => page.getByRole("button", { name: /transition|Change lifecycle|lifecycle/i }).first().click(),
    async (page, dialog) => dialog.getByRole("combobox").first().selectOption({ index: 1 })],
};

for (const theme of ["light", "dark"]) for (const width of [1440, 390]) for (const [name, [path, open, prepare]] of Object.entries(SCREENS)) {
  if (["kill-switch", "support-access"].includes(name) && width < 500) continue;   // these two actions are desktop only
  test(`${name} ${theme} ${width}`, async ({ browser }) => {
    test.setTimeout(45_000);
    const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 }, reducedMotion: "reduce" });
    await loginAs(ctx, STAFF);
    await ctx.addInitScript((dark) => localStorage.setItem("zoiko-billing-dark-mode", String(dark)), theme === "dark");
    const page = await ctx.newPage();
    page.setDefaultTimeout(12_000);
    await page.goto(`${WEB}${path}`);
    await open(page);
    const dialog = page.getByRole("dialog").first();
    await expect(dialog).toBeVisible();
    if (prepare) await prepare(page, dialog);
    const sent = [];
    page.on("request", (r) => { if (["POST", "PUT", "PATCH", "DELETE"].includes(r.method()) && !/reason-help/.test(r.url())) sent.push(`${r.method()} ${r.url()}`); });
    const words = (await dialog.getByTestId("suggested-reason").first().innerText()).trim();
    const box = dialog.locator("textarea").first();
    await expect(box).toHaveValue("");                                     // never filled in without the click
    await dialog.getByRole("button", { name: "Use this reason" }).first().click();
    await expect(box).toHaveValue(words);
    await box.press("End");
    await box.pressSequentially(" Checked.");
    await expect(box).toHaveValue(/Checked\.$/);                           // still editable
    await dialog.getByRole("button", { name: "Use this reason" }).first().hover();   // its words stay readable under the mouse too
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${SHOTS}/${name}-${theme}-${width}.png` });
    const bad = (await runAxe(page, { include: "[role=dialog]" })).map((v) => `${v.id} ${v.nodes.map((n) => `${n.target} ${n.why}`).join(" | ")}`);
    expect(bad).toEqual([]);
    expect(sent).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)).toBe(false);
    await ctx.close();
  });
}
