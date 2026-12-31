// Item 346 (31 Dec 2026): the company's address against My Organization and Billing Settings, on both pages, and the whole way from
// "Use this address" to My Organization. LOCAL throw-away backend only (see README.md). TCC_SHOTS=before|after picks the folder.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs, runAxe } from "./helpers.js";

const PHASE = process.env.TCC_SHOTS || "after";
const NEW = PHASE === "after";
const SHOTS = process.env.TCC_SHOTS_DIR || fileURLToPath(new URL(`../../docs/ux/screenshots/address-346/${PHASE}/`, import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const ORG = "org-admin@zoikolocal.com";
const ENTITIES = "/billing/tax/governance/entities", MINE = "/organization-admin/organization";
const BOX = "[data-testid=address-copies]";

for (const [name, path, ready] of [["346-company-page", ENTITIES, "PRIMARY —"], ["346-my-organization", MINE, "Contact & address"]]) {
  test(`shots ${name}`, async ({ browser }) => {
    test.setTimeout(110_000);
    const problems = [];
    for (const theme of ["light", "dark"]) for (const width of [1440, 390]) {
      const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 }, reducedMotion: "reduce" });
      await loginAs(ctx, ORG);
      await ctx.addInitScript((dark) => localStorage.setItem("zoiko-billing-dark-mode", String(dark)), theme === "dark");
      const page = await ctx.newPage();
      await page.goto(`${WEB}${path}`);
      await page.getByText(ready).first().waitFor({ timeout: 25_000 });
      if (NEW) {
        const box = page.locator(BOX);
        await box.waitFor();
        await box.evaluate((e) => e.scrollIntoView({ block: "center" }));
      }
      await page.waitForTimeout(700);
      if (NEW) {
        for (const v of await runAxe(page, { include: BOX })) problems.push(`${theme} ${width}: ${v.id} ${v.nodes.map((n) => `${n.target} ${n.why}`).join(" | ")}`);
        if (await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)) problems.push(`${theme} ${width}: the page scrolls sideways`);
      }
      await page.screenshot({ path: `${SHOTS}/${name}-${theme}-${width}.png` });
      await ctx.close();
    }
    expect(problems).toEqual([]);
  });
}

test("journey: the HMRC address is saved, then My Organization and Billing Settings are updated by one click each", async ({ browser }) => {
  test.setTimeout(110_000);
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
  await loginAs(ctx, ORG);
  const page = await ctx.newPage();
  await page.goto(`${WEB}${ENTITIES}`);
  await page.getByTestId("checked-address-1").getByRole("button", { name: "Use this address" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Update the company address" }).click();
  await expect(page.getByTestId("checked-address-1")).toHaveCount(0);
  const box = page.locator(BOX);
  await expect(box).toContainText("5 Sample Road, Leeds");
  const button = box.getByRole("button", { name: "Update My Organization" });
  await button.focus();
  await page.keyboard.press("Enter");
  await expect(box.getByRole("status")).toHaveText("My Organization now has this address.");
  await page.screenshot({ path: `${SHOTS}/346-after-the-click-light-1440.png` });
  await page.goto(`${WEB}${MINE}`);
  await expect(page.getByText("5 Sample Road", { exact: true })).toBeVisible();
  await page.locator(BOX).getByRole("button", { name: "Update Billing Settings" }).click();
  await expect(page.locator(BOX).getByRole("status")).toHaveText("Billing Settings now has this address.");
  await page.reload();
  await page.getByText("5 Sample Road", { exact: true }).waitFor();
  await page.waitForTimeout(1500);
  await expect(page.locator(BOX)).toHaveCount(0);
  await ctx.close();
});
