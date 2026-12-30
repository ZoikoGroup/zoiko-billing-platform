// Finance Approver round, items 294 to 309 (30 Dec 2026): what a Finance Approver sees, at 1440 and 390, and a check that no
// page scrolls sideways. LOCAL throw-away backend only (see README.md). TCC_SHOTS=before|after picks the folder.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs } from "./helpers.js";

const PHASE = process.env.TCC_SHOTS || "after";
const NEW = PHASE === "after";
const SHOTS = process.env.TCC_SHOTS_DIR || fileURLToPath(new URL(`../../docs/ux/screenshots/finance-approver/${PHASE}/`, import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const FA = "finance@zoikolocal.com", ORG = "org-admin@zoikolocal.com";
const LISTS = /\/api\/v1\/(approvals(\/my-work|\/counts)?|my-actions)(\?.*)?$/;

const VIEWS = [
  { name: "303-sign-in", path: "/login" },
  { name: "294-after-sign-in", path: NEW ? "/billing/my-work" : "/billing/approvals", who: FA },
  ...(NEW ? [{ name: "294-my-work-empty", path: "/billing/my-work", who: FA, nothingWaits: true },
    { name: "304-what-can-i-do", path: "/billing/my-work", who: FA, open: (p) => p.getByRole("button", { name: "What can I do here?" }).click() }] : []),
  { name: "297-approvals", path: "/billing/approvals", who: FA },
  { name: "297-approvals-empty", path: "/billing/approvals", who: FA, nothingWaits: true },
  { name: "300-tax-overview", path: "/billing/tax/dashboard", who: FA },
  { name: "300-tax-overview-org-admin", path: "/billing/tax/dashboard", who: ORG },
  { name: "302-billing-dashboard", path: "/billing", who: FA },
  { name: "296-credit-notes", path: "/billing/credit-notes", who: FA },
  { name: "296-write-offs", path: "/billing/write-offs", who: FA },
  { name: "295-finance-controls", path: "/billing/finance/period-close", who: FA },
];

for (const view of VIEWS) {
  test(view.name, async ({ browser }) => {
    test.setTimeout(100_000);
    const problems = [];
    for (const width of [1440, 390]) {
      const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 } });
      if (view.who) await loginAs(ctx, view.who);
      const page = await ctx.newPage();
      // Nothing waits: the server's own answer without its waiting items (the decided ones stay).
      if (view.nothingWaits) await page.route(LISTS, async (r) => {
        const answer = await r.fetch(); const body = await answer.json();
        await r.fulfill({ response: answer, json: { ...body, items: [], waiting: [], mine: 0, total: 0, waiting_for_me: 0, counts: { ...body.counts, total: 0, mine: 0 },
          ...(body.figures ? { figures: { ...body.figures, waiting: 0, oldest: null } } : {}) } });
      });
      await page.goto(`${WEB}${view.path}`);
      await page.locator("h1, h2").first().waitFor({ timeout: 25_000 });
      await page.waitForLoadState("networkidle", { timeout: 4_000 }).catch(() => {});
      await page.waitForTimeout(900);
      if (view.open) { await view.open(page); await page.waitForTimeout(500); }
      const wide = await page.evaluate(() => {
        const over = (e) => e.scrollWidth > e.clientWidth + 1;
        const bad = over(document.documentElement) ? ["page"] : [];
        for (const e of (document.querySelector("main") || document.body).querySelectorAll("*")) {
          const r = e.getBoundingClientRect();
          if (r.width && r.right > window.innerWidth + 1 && !e.children.length && !e.closest(".overflow-x-auto, .sr-only, nav, pre")) bad.push(`${e.tagName} ${String(e.textContent).slice(0, 40)}`);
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
