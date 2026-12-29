// Tax Control Center, items 143-158 (29 Dec 2026): screenshots at 1440, 1024 and 390, and a check that nothing overflows
// sideways and that the pinned step bar hides what scrolls behind it. LOCAL throw-away backend only (see README.md).
// TCC_SHOTS=before|after picks the folder under docs/ux/screenshots/tcc-guided/.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs } from "./helpers.js";

test.describe.configure({ mode: "serial" });
const PHASE = process.env.TCC_SHOTS || "after";
const SHOTS = fileURLToPath(new URL(`../../docs/ux/screenshots/tcc-guided/${PHASE}/`, import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const SIZES = [[1440, 900], [1024, 768], [390, 844]];
const REVIEWER = "tax-reviewer@zoikolocal.com", PUBLISHER = "tax-publisher@zoikolocal.com";

const VIEWS = [
  { name: "overview", path: "overview", who: REVIEWER },
  { name: "inbox", path: "inbox", who: PUBLISHER },
  { name: "sources-list", path: "sources", who: REVIEWER },
  { name: "sources-register-dialog", path: "sources", who: REVIEWER, open: (p) => p.getByRole("button", { name: "Register source" }).click() },
  { name: "sources-panel", path: "sources", who: REVIEWER, open: (p) => openRow(p, /A New Tax System/) },
  { name: "monitoring", path: "source-monitoring", who: REVIEWER },
  { name: "rates-list", path: "rates", who: REVIEWER },
  { name: "rates-panel", path: "rates", who: PUBLISHER, open: (p) => openRow(p, /AU STANDARD #36/) },
  { name: "rates-panel-scrolled", path: "rates", who: PUBLISHER, open: async (p) => { await openRow(p, /AU STANDARD #36/); await scrollBody(p, 380); } },
  { name: "rates-enter-dialog", path: "rates", who: REVIEWER, open: (p) => p.getByRole("button", { name: "Stage rate" }).click() },
  { name: "availability", path: "availability", who: REVIEWER },
  { name: "availability-panel", path: "availability", who: PUBLISHER, open: (p) => openRow(p) },
  { name: "rule-packs", path: "rule-packs", who: REVIEWER },
  { name: "rule-packs-panel", path: "rule-packs", who: REVIEWER, open: (p) => openRow(p) },
  { name: "tax-codes", path: "tax-codes", who: REVIEWER },
  { name: "tax-codes-panel", path: "tax-codes", who: REVIEWER, open: (p) => openRow(p) },
  // Items 162-177. Their "before" pictures are of the pages as items 143-161 left them.
  { name: "new-register-draft", path: "rule-packs", who: REVIEWER, open: async (p) => {
    await p.getByRole("button", { name: /^United Kingdom/ }).click();
    if (PHASE === "after") await p.getByRole("button", { name: "Register draft" }).first().click();
    else await p.getByRole("listitem", { name: "GB-VAT-DOMESTIC-SERVICES" }).scrollIntoViewIfNeeded();
  } },
  { name: "new-golden-report", path: "rule-packs", who: REVIEWER, open: async (p) => {
    await openRow(p, /#1$/);
    await p.getByRole("dialog").getByRole("button", { name: /^Attach golden-test report/ }).first().click();
  } },
  { name: "new-au-pack-panel", path: "rule-packs", who: PUBLISHER, open: (p) => openRow(p, /#2$/) },
  { name: "new-market-duties", path: "availability", who: PUBLISHER, open: (p) => openRow(p, /#3$/) },
  { name: "new-market-approve", path: "availability", who: PUBLISHER, open: async (p) => {
    await openRow(p, /#1$/);
    await p.getByRole("dialog").getByRole("button", { name: /^Approve/ }).first().click();
  } },
  { name: "new-gate-references", path: "availability", who: REVIEWER, open: async (p) => {
    await openRow(p, /#4$/);
    const amend = p.getByRole("dialog").getByRole("button", { name: /^Amend/ }).first();
    if (!(await amend.isVisible())) await p.getByRole("dialog").getByText(/^More/).first().click();        // a phone folds the extra actions
    await amend.click();
    const pick = p.getByRole("button", { name: PHASE === "after" ? "Insert reference for gate 02" : "Pick the evidence of gate 02 from the registry" });
    await pick.scrollIntoViewIfNeeded();
    await pick.click();
  } },
  { name: "new-market-gates", path: "availability", who: REVIEWER, open: async (p) => {
    await openRow(p, /#4$/);
    await p.getByRole("dialog").getByRole("heading", { name: /^Launch gates/ }).evaluate((h) => h.scrollIntoView({ block: "start" }));
  } },
  { name: "new-tenant-approvals", path: "../tax-approvals", who: PUBLISHER, open: (p) => p.getByText("Activation #2", { exact: true }).first().evaluate((h) => h.scrollIntoView({ block: "center" })) },
];
async function openRow(p, name) {
  const button = p.locator('section[aria-labelledby$="-title"]').getByRole("button", { name: name || /^Open (?!page)/ }).first();
  for (let i = 0; i < 6 && !(await button.count()); i += 1) {
    const more = p.getByRole("button", { name: "Load more" });
    if (!(await more.count())) break;
    await more.first().click();
    await p.waitForTimeout(500);
  }
  await button.click();
  await p.waitForTimeout(1500);                  // the panel's own requests
}
const scrollBody = (p, y) => p.evaluate((top) => {
  const d = [...document.querySelectorAll('[role="dialog"]')].pop();
  const body = [...d.querySelectorAll("*")].find((e) => e.scrollHeight > e.clientHeight + 40 && getComputedStyle(e).overflowY === "auto");
  if (body) body.scrollTop = top;
}, y);

for (const view of VIEWS) {
  test(view.name.replace("new-", "item 162-177: "), async ({ browser }) => {
    test.setTimeout(120_000);
    const problems = [];
    for (const [width, height] of SIZES) {
      const ctx = await browser.newContext({ viewport: { width, height } });
      await loginAs(ctx, view.who);
      const page = await ctx.newPage();
      // The dev server can drop a page file under load ("Zoiko Billing was updated"): open the page again, at most 3 times.
      for (let tries = 0; tries < 3; tries += 1) {
        await page.goto(`${WEB}/super-admin/tax/${view.path}`);
        if (await page.locator("section h2, main h1").first().waitFor({ timeout: 25_000 }).then(() => true, () => false)) break;
      }
      await page.waitForLoadState("networkidle").catch(() => {});
      if (view.open) { await view.open(page); await page.waitForTimeout(1200); }
      const wide = await page.evaluate(() => {
        const d = [...document.querySelectorAll('[role="dialog"]')].pop();
        const over = (e) => e.scrollWidth > e.clientWidth + 1;
        const bad = [];
        if (over(document.documentElement)) bad.push("page");
        // Children of <main> that are clipped by it count too: overflow-x: clip hides them instead of scrolling.
        const root = d || document.querySelector("main");
        for (const e of root.querySelectorAll("*")) {
          const r = e.getBoundingClientRect();
          if (r.width && r.right > window.innerWidth + 1 && !e.closest(".overflow-x-auto, .sr-only, nav, pre") && e.children.length === 0) bad.push(`${e.tagName} ${String(e.textContent).slice(0, 40)}`);
        }
        return bad.slice(0, 5);
      });
      if (wide.length) problems.push(`${width}: ${wide.join(" | ")}`);
      await page.screenshot({ path: `${SHOTS}${view.name}-${width}.png` });
      await ctx.close();
    }
    if (PHASE === "before") console.log(view.name, problems); else expect(problems).toEqual([]);
  });
}

// Item 143: at every point of the pinned bar, the bar is what is on top. Before the fix, the text scrolled in its 20px gap.
test("nothing shows above or through the pinned bar", async ({ browser }) => {
  test.setTimeout(120_000);
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await loginAs(ctx, PUBLISHER);
  const page = await ctx.newPage();
  await page.goto(`${WEB}/super-admin/tax/rates`);
  await openRow(page, /AU STANDARD #36/);
  await scrollBody(page, 380);
  await page.waitForTimeout(300);
  const covered = await page.evaluate(() => {
    const dialog = [...document.querySelectorAll('[role="dialog"]')].pop();
    const bar = dialog.querySelector("[data-stuck]");
    const box = bar.getBoundingClientRect();
    const body = bar.closest(".overflow-y-auto").getBoundingClientRect();
    const bad = [];
    for (let y = body.top + 1; y < box.bottom - 1; y += 4) {
      for (let x = body.left + 4; x < body.right - 24; x += 40) if (!bar.contains(document.elementFromPoint(x, y))) bad.push([Math.round(x), Math.round(y)]);
    }
    return { bad: bad.slice(0, 5), background: getComputedStyle(bar).backgroundColor };
  });
  expect(covered.bad).toEqual([]);
  expect(covered.background).not.toMatch(/rgba\(.*, 0(\.\d+)?\)$/);
  await ctx.close();
});
