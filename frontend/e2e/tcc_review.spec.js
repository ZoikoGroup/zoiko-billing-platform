// Tax Control Center, items 179-202 (29 Dec 2026): screenshots at 1440, 1280 and 390 (179-185) or 1440 and 390 (186-202), and a
// check that no page and no list scrolls sideways. LOCAL throw-away backend only (see README.md).
// TCC_SHOTS=before|after picks the folder under docs/ux/screenshots/tcc-review/. "before" is the app as items 143-177 left it.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs } from "./helpers.js";

const PHASE = process.env.TCC_SHOTS || "after";
const NEW = PHASE === "after";
const SHOTS = process.env.TCC_SHOTS_DIR || fileURLToPath(new URL(`../../docs/ux/screenshots/tcc-review/${PHASE}/`, import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const ALL = [1440, 1280, 390], TWO = [1440, 390];
const REVIEWER = "tax-reviewer@zoikolocal.com", PUBLISHER = "tax-publisher@zoikolocal.com";
const TCC = "/super-admin/tax/", PILOT = "/super-admin/pilot-readiness";
const MARKETS = 'section[aria-labelledby="availability-title"]';

const button = (root, name) => root.getByRole("button", { name }).first();
const dialog = (p) => p.getByRole("dialog").last();
const top = (l) => l.evaluate((e) => e.scrollIntoView({ block: "start" }));
async function market(p, name) {
  await p.locator(MARKETS).getByRole("button", { name }).first().click();
  await p.waitForTimeout(1500);
}
const review = async (p) => { await p.locator('section[aria-labelledby="inbox-title"]').locator("tr, li").filter({ hasText: /#7 · AU GST|Australia GST, digital services to consumers/ }).getByRole("button", { name: /^Review and approve/ }).first().click(); await p.waitForTimeout(1500); };
const showClosed = async (p) => {
  const box = p.getByRole("checkbox", { name: NEW ? /Hide closed/ : /withdrawn/i });
  if (await box.count()) await box.first().click();
  await p.waitForTimeout(1500);
};
const waiting = (p) => p.locator(MARKETS).locator("tr, li").filter({ hasText: "In approval" }).filter({ hasText: "AU" }).getByRole("button", { name: /^Open/ }).first();
const openWaiting = async (p) => { await waiting(p).click(); await p.waitForTimeout(1500); };
const australia = async (p) => { await button(p, NEW ? "Australia" : "AU").click(); await p.waitForTimeout(1500); };

const VIEWS = [
  { name: "179-182-inbox-review", path: `${TCC}inbox`, who: PUBLISHER, sizes: ALL, open: review },
  { name: "180-approve-dialog", path: `${TCC}availability`, who: PUBLISHER, sizes: ALL, open: async (p) => { await openWaiting(p); await button(dialog(p), /^Approve/).click(); } },
  { name: "181-rejected-market", path: `${TCC}availability`, who: REVIEWER, sizes: ALL, open: async (p) => {
    await showClosed(p);
    await p.locator(MARKETS).locator("tr, li").filter({ hasText: "Rejected" }).getByRole("button", { name: /^Open/ }).first().click();
    await p.waitForTimeout(1500);
    if (NEW) await button(dialog(p), "Draft a corrected copy").click();
  } },
  { name: "182-202-inbox", path: `${TCC}inbox`, who: PUBLISHER, sizes: ALL },
  { name: "183-196-availability", path: `${TCC}availability`, who: REVIEWER, sizes: ALL, open: (p) => top(p.locator(MARKETS)) },
  { name: "183-closed-shown", path: `${TCC}availability`, who: REVIEWER, sizes: ALL, open: async (p) => { await showClosed(p); await top(p.locator(MARKETS)); } },
  { name: "185-sources", path: `${TCC}sources`, who: REVIEWER, sizes: ALL },
  { name: "185-rates", path: `${TCC}rates`, who: REVIEWER, sizes: ALL },
  { name: "185-rule-packs", path: `${TCC}rule-packs`, who: REVIEWER, sizes: ALL },
  { name: "186-198-pilot-readiness-uk", path: PILOT, who: PUBLISHER, sizes: TWO, full: true },
  { name: "189-192-pilot-readiness-au", path: PILOT, who: PUBLISHER, sizes: TWO, open: australia, full: true },
  { name: "191-199-overview", path: `${TCC}overview`, who: PUBLISHER, sizes: TWO, full: true },
  { name: "193-tabs", path: `${TCC}retro`, who: REVIEWER, sizes: TWO },
  { name: "194-195-market-details", path: `${TCC}availability`, who: PUBLISHER, sizes: TWO, open: async (p) => {
    await openWaiting(p);
    await top(dialog(p).getByRole("heading", { name: /^Launch gates/ }));
  } },
  { name: "200-201-warning-and-sidebar", path: "/super-admin/tax/rates", who: REVIEWER, sizes: TWO, open: async (p) => {
    if (NEW) await button(p, /^Hide this warning/).click();
    const nav = p.getByRole("navigation", { name: "Super Admin navigation" });
    if ((p.viewportSize().width) < 1024) await button(p, "Toggle navigation").click();
    await nav.evaluate((e) => { e.scrollTop = 260; });
  } },
];

for (const view of VIEWS) {
  test(view.name, async ({ browser }) => {
    test.setTimeout(150_000);
    const problems = [];
    for (const width of view.sizes) {
      const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 } });
      await loginAs(ctx, view.who);
      const page = await ctx.newPage();
      for (let tries = 0; tries < 3; tries += 1) {
        await page.goto(`${WEB}${view.path}`);
        if (await page.locator("section h2, main h1").first().waitFor({ timeout: 25_000 }).then(() => true, () => false)) break;
      }
      await page.waitForLoadState("networkidle").catch(() => {});
      if (view.open) { await view.open(page); await page.waitForTimeout(900); }
      if (view.full) {                                       // the page scrolls inside the shell: a window as tall as the content
        const height = await page.evaluate(() => Math.ceil(Math.max(...[...document.querySelectorAll("main section")].map((e) => e.getBoundingClientRect().bottom + window.scrollY)) + 40));
        await page.setViewportSize({ width, height: Math.max(700, Math.min(height, 6000)) });
        await page.waitForTimeout(600);
      }
      const wide = await page.evaluate(() => {
        const over = (e) => e.scrollWidth > e.clientWidth + 1;
        const bad = over(document.documentElement) ? ["page"] : [];
        for (const e of document.querySelectorAll("main .overflow-x-auto")) if (e.querySelector("table") && over(e)) bad.push(`list +${e.scrollWidth - e.clientWidth}`);
        const root = [...document.querySelectorAll('[role="dialog"]')].pop() || document.querySelector("main");
        for (const e of root.querySelectorAll("*")) {
          const r = e.getBoundingClientRect();
          if (r.width && r.right > window.innerWidth + 1 && !e.closest(".overflow-x-auto, .sr-only, nav, pre") && e.children.length === 0) bad.push(`${e.tagName} ${String(e.textContent).slice(0, 40)}`);
        }
        return bad.slice(0, 5);
      });
      if (wide.length) problems.push(`${width}: ${wide.join(" | ")}`);
      await page.screenshot({ path: `${SHOTS}/${view.name}-${width}.png` });
      await ctx.close();
    }
    if (NEW) expect(problems).toEqual([]); else console.log(view.name, problems);
  });
}

if (NEW) {
  // Item 185: no list scrolls sideways at any width from 1280 to 1440.
  const SECTIONS = [["inbox", "sources", "source-monitoring", "rates", "availability"], ["rule-packs", "explorer", "tax-codes", "providers", "fx-policy"], ["verification", "licences", "findings", "shadow", "retro"]];
  for (const [n, sections] of SECTIONS.entries()) {
    test(`every list fits from 1280 to 1440px (${n + 1})`, async ({ browser }) => {
      test.setTimeout(120_000);
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      await loginAs(ctx, REVIEWER);
      const page = await ctx.newPage();
      const bad = [];
      for (const section of sections) {
        await page.goto(`${WEB}${TCC}${section}`);
        await page.locator("main section h2").first().waitFor({ timeout: 25_000 });
        await page.locator("main table").first().waitFor({ timeout: 5_000 }).catch(() => {});      // some pages have no list
        await page.waitForTimeout(600);
        for (const width of [1280, 1300, 1360, 1400, 1439, 1440]) {
          await page.setViewportSize({ width, height: 900 });
          await page.waitForTimeout(120);
          const over = await page.evaluate(() => [...document.querySelectorAll("main .overflow-x-auto")].filter((e) => e.querySelector("table")).map((e) => e.scrollWidth - e.clientWidth));
          if (over.some((x) => x > 1)) bad.push(`${section} ${width}: ${over}`);
        }
      }
      expect(bad).toEqual([]);
      await ctx.close();
    });
  }

  // Item 193: whichever tab is open, all of it can be seen.
  test("the active tab is always fully visible", async ({ browser }) => {
    test.setTimeout(180_000);
    for (const width of [1440, 390]) {
      const ctx = await browser.newContext({ viewport: { width, height: 800 } });
      await loginAs(ctx, REVIEWER);
      const page = await ctx.newPage();
      for (const section of ["overview", "sources", "rule-packs", "licences", "retro"]) {
        await page.goto(`${WEB}${TCC}${section}`);
        const tab = page.locator('nav[aria-label="Tax Control Center sections"] [aria-current="page"]');
        await tab.waitFor();
        await page.waitForTimeout(400);
        const box = await tab.evaluate((t) => { const a = t.getBoundingClientRect(), b = t.closest('[data-testid="scroll-row"]').querySelector("div").getBoundingClientRect(); return [a.left - b.left, b.right - a.right]; });
        expect(Math.min(...box), `${section} at ${width}`).toBeGreaterThanOrEqual(-1);
      }
      await ctx.close();
    }
  });
}
