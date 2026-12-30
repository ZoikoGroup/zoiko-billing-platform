// Smart round 2, items 236-255 (30 Dec 2026): screenshots at 1440 and 390 (1280 for lists, 1024 for Legal entities), and a
// check that no page or list scrolls sideways. LOCAL throw-away backend only (see README.md).
// TCC_SHOTS=before|after picks the folder under docs/ux/screenshots/smart-round2/. "before" is the app as items 203-235 left it.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs } from "./helpers.js";

const PHASE = process.env.TCC_SHOTS || "after";
const NEW = PHASE === "after";
const SHOTS = process.env.TCC_SHOTS_DIR || fileURLToPath(new URL(`../../docs/ux/screenshots/smart-round2/${PHASE}/`, import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const LIST = [1440, 1280, 390], TWO = [1440, 390], LAYOUT = [1440, 1024, 390];
const u = (n) => `${n}@zoikolocal.com`;
const ORG = u("org-admin"), PUBLISHER = u("tax-publisher"), REVIEWER = u("tax-reviewer");
const TCC = "/super-admin/tax/", GOV = "/billing/tax/governance/";

const settle = (p, ms = 1500) => p.waitForTimeout(ms);
const button = (root, name) => root.getByRole("button", { name }).first();
const dialog = (p) => p.getByRole("dialog").last();

const VIEWS = [
  { name: "252-255-legal-entities", path: `${GOV}entities`, who: ORG, sizes: LAYOUT },
  { name: "237-240-availability", path: `${TCC}availability`, who: REVIEWER, sizes: LIST },
  { name: "238-sources", path: `${TCC}sources`, who: REVIEWER, sizes: LIST },
  { name: "243-246-pilot-readiness", path: "/super-admin/pilot-readiness", who: PUBLISHER, sizes: TWO, open: async (p) => { await button(p, "Australia").click(); await settle(p); }, full: true },
  { name: "245-registrations", path: `${GOV}registrations`, who: ORG, sizes: LIST },
  { name: "247-248-products", ownScroll: true, path: "/billing/products", who: ORG, sizes: LIST },
  { name: "248-customers", path: "/billing/customers", who: ORG, sizes: LIST },
  { name: "249-new-invoice", unlimited: true, path: "/billing/invoices", who: ORG, sizes: TWO, open: async (p) => { await button(p, /(New|Create|Add) invoice/i).click(); } },
  // items 260 to 277: on a copy of the demo data with a governed Australian company, two of its customers and a held draft
  { name: "260-261-new-customer", path: "/billing/customers", who: ORG, sizes: TWO, unlimited: true, open: async (p) => { await button(p, /(New|Add|Create) customer/i).click(); } },
  { name: "267-dashboard", ownScroll: true, path: "/billing", who: ORG, sizes: TWO, open: async (p) => { await p.getByText("Revenue & collections").first().evaluate((e) => e.scrollIntoView({ block: "start" })); } },
  { name: "268-272-customer-edit", path: "/billing/customers/7", who: ORG, sizes: TWO, open: async (p) => { await button(p, /^Edit/).click(); await settle(p, 500); await p.getByLabel(/Billing (street )?address/i).first().or(p.getByText("Billing Address").first()).first().scrollIntoViewIfNeeded(); } },
  { name: "270-273-held-invoice", path: "/billing/invoices/4", who: ORG, sizes: TWO },
  { name: "271-274-setup-customers", path: `${GOV}country-setup?country=AU&entity=3`, who: ORG, sizes: TWO, open: async (p) => { const s = p.getByTestId("setup-step-6"); const b = s.getByRole("button").first(); if ((await b.getAttribute("aria-expanded")) === "false") await b.click(); await settle(p, 400); await s.evaluate((e) => e.scrollIntoView({ block: "start" })); } },
  ...(NEW ? [{ name: "273-confirm-address", path: "/billing/invoices/4", who: ORG, sizes: TWO, open: async (p) => { await button(p, "Confirm the address").click(); } }] : []),
  ...["empty", "list"].flatMap((s) => [[ORG, "org-admin"], [u("finance"), "finance-approver"]].map(([who, r]) => ({ name: `277-approvals-${s}-${r}`, path: "/billing/approvals", who, sizes: TWO, nothingWaits: s === "empty" }))),
  { name: "277-approvals-decided", path: "/billing/approvals?tab=decided", who: ORG, sizes: TWO },
  ...(NEW ? [
    { name: "242-launch-a-country", path: `${TCC}launch`, who: REVIEWER, sizes: TWO, open: async (p) => { await button(p, /Australia/).click(); } },
    { name: "240-draft-all", path: `${TCC}availability?country=AU`, who: REVIEWER, sizes: TWO, open: async (p) => { await p.evaluate(() => window.localStorage.setItem("zoiko.tcc.country", "AU")); await p.reload(); await button(p, /Draft all sale types/).click({ timeout: 15_000 }); await settle(p); } },
    { name: "238-manifest", path: `${TCC}sources`, who: REVIEWER, sizes: TWO, open: async (p) => { await button(p, "Compare with manifest").click(); } },
    { name: "278-invite-first-admin", path: "/super-admin/organizations/2", who: PUBLISHER, sizes: TWO, open: async (p) => { await button(p, "Invite the first Org Admin").click(); } },
  ] : []),
  { name: "278-organization", path: "/super-admin/organizations/2", who: PUBLISHER, sizes: TWO, open: async (p) => { await p.getByText("Administrators & Users").first().evaluate((e) => e.scrollIntoView({ block: "center" })); } },
  { name: "251-next-step", path: `${GOV}country-setup?country=AU&entity=3`, who: ORG, sizes: TWO },
];

for (const view of VIEWS) {
  test(view.name, async ({ browser }) => {
    test.setTimeout(150_000);
    const problems = [];
    for (const width of view.sizes) {
      const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 } });
      await loginAs(ctx, view.who);
      const page = await ctx.newPage();
      // the demo organization has no plan: without its limit the page behaves as on an unlimited plan, so the form can be shown
      // nothing waits: the same answer of the server without its waiting items (the decided ones stay)
      if (view.nothingWaits) await page.route(/\/api\/v1\/approvals(\?.*)?$/, async (r) => {
        const answer = await r.fetch(); const body = await answer.json();
        await r.fulfill({ response: answer, json: { ...body, items: [], counts: { ...body.counts, total: 0, mine: 0 }, waiting_for_zoiko: { ...body.waiting_for_zoiko, count: 0, items: [] } } });
      });
      if (view.unlimited) await page.route("**/plan-limits*", (r) => r.abort());
      for (let tries = 0; tries < 3; tries += 1) {
        await page.goto(`${WEB}${view.path}`);
        if (await page.locator("main h1, main h2").first().waitFor({ timeout: 25_000 }).then(() => true, () => false)) break;
      }
      await page.waitForLoadState("networkidle", { timeout: 4_000 }).catch(() => {});
      await settle(page, 800);
      if (view.open) { await view.open(page); await settle(page, 700); }
      if (view.full) {
        const height = await page.evaluate(() => Math.ceil(Math.max(...[...document.querySelectorAll("main section")].map((e) => e.getBoundingClientRect().bottom + window.scrollY)) + 40));
        await page.setViewportSize({ width, height: Math.max(700, Math.min(height, 6000)) });
        await settle(page, 600);
      }
      const wide = await page.evaluate(() => {
        const over = (e) => e.scrollWidth > e.clientWidth + 1;
        const bad = over(document.documentElement) ? ["page"] : [];
        if (document.documentElement.scrollTop) bad.push("the shell itself scrolled");      // only the area under the top bar may scroll
        for (const e of document.querySelectorAll("main .overflow-x-auto")) if (e.querySelector("table") && over(e)) bad.push(`list +${e.scrollWidth - e.clientWidth}`);
        const root = [...document.querySelectorAll('[role="dialog"]')].pop() || document.querySelector("main");
        for (const e of root.querySelectorAll("*")) {
          const r = e.getBoundingClientRect();
          if (r.width && r.right > window.innerWidth + 1 && !e.closest(".overflow-x-auto, .sr-only, nav, pre") && e.children.length === 0) bad.push(`${e.tagName} ${String(e.textContent).slice(0, 40)}`);
        }
        return bad.slice(0, 5);
      });
      // ownScroll: these lists already scrolled inside their own box before this round, and their columns were not changed
      if (view.ownScroll) wide.splice(0, wide.length, ...wide.filter((x) => !x.startsWith("list +")));
      if (wide.length) problems.push(`${width}: ${wide.join(" | ")}`);
      await page.screenshot({ path: `${SHOTS}/${view.name}-${width}.png` });
      await ctx.close();
    }
    if (NEW) expect(problems).toEqual([]); else console.log(view.name, problems);
  });
}
