// Items 296, 306, 307 and 309 (30 Dec 2026): signs in as a Finance Approver, opens EVERY link of their menu and the first record of
// every list, at 1440 and 390, and fails on a 403, an error screen, an enabled button that changes something, an endless
// spinner or anything cut off sideways. LOCAL throw-away backend only (see README.md).
import { expect, test } from "@playwright/test";
import { WEB, loginAs } from "./helpers.js";

const FA = "finance@zoikolocal.com";
const API = process.env.E2E_API_URL || "http://127.0.0.1:8011";
const LISTS = ["customers", "invoices", "credit-notes", "debit-notes", "payments", "refunds", "write-offs", "disputes"];
// What changes a record. Deciding a request (Approve / Reject), exporting and asking for a report are the Finance Approver's own work.
const WRITES = /^(\+ ?)?(add|new|create|edit|delete|remove|void|send|resend|issue|record|import|archive|restore|activate|deactivate|suspend|cancel|apply|allocate|refund|write off|raise|submit|save|update|mark|upload|configure|set up|pause|resume|convert|duplicate|clone|request|propose|assign|reverse|connect|retry payment|complete|finali[sz]e|process|open dispute|log|adjust|transfer|expire)\b/i;
const NOT_WRITES = /^(apply (custom )?(range|dates|filters?)|cancel$|save view|open)/i;
// The one exception: only a Finance Approver may void an issued debit note (backend get_current_finance_approver), so it stays on that page.
const THEIR_OWN = (n, path) => n === "Void, as Finance Approver" && /^\/billing\/debit-notes\/\d+$/.test(path);
const ERROR_TEXT = /could not be loaded|couldn't load|failed to (load|fetch)|something went wrong|page not found|you don't have (access|permission)|not allowed|permission denied/i;

const settled = async (page) => {
  await page.locator("main h1, main h2").first().waitFor({ timeout: 20_000 });
  await page.waitForLoadState("networkidle", { timeout: 4_000 }).catch(() => {});
  await page.waitForTimeout(500);
};

/** Everything wrong with the page now on the screen. */
async function look(page, width) {
  const found = [];
  const main = page.locator("main");
  const text = await main.innerText();
  const err = text.match(ERROR_TEXT);
  if (err) found.push(`error screen: "${err[0]}"`);
  if (await main.locator(".animate-spin:visible").count()) found.push("still spinning");
  // A state must be said in words. (An empty optional column of a table row may show a dash.)
  const dash = await main.evaluate((m) => [...m.querySelectorAll("*")].filter((e) => !e.children.length && e.textContent.trim() === "—" && e.offsetParent && !e.closest("td, tr, [role=row], [role=cell], li")).map((e) => e.parentElement.innerText.replace(/\s+/g, " ").slice(0, 60)));
  if (dash.length) found.push(`a bare dash: ${dash.join(" | ")}`);
  const names = await main.locator("button:visible:enabled, a[href*='/create']:visible, a[href*='/edit']:visible, a[href*='/settings']:visible, [role=menuitem]:visible").evaluateAll((els) => els
    .filter((e) => !e.closest("[data-testid=review-drawer]"))
    .map((e) => (e.getAttribute("aria-label") || e.innerText || e.title || "").trim().replace(/\s+/g, " ")));
  for (const n of new Set(names)) if (WRITES.test(n) && !NOT_WRITES.test(n) && !THEIR_OWN(n, new URL(page.url()).pathname)) found.push(`write button: "${n}"`);
  if (process.env.FA_LIST) console.log(width, new URL(page.url()).pathname, JSON.stringify([...new Set(names)].filter((n) => n.length < 50).slice(0, 60)));
  // Every "more actions" menu on the page: open the first one and read it.
  const more = main.getByRole("button", { name: /more actions|row actions|^actions/i }).first();
  if (await more.isVisible().catch(() => false)) {
    await more.click();
    await page.waitForTimeout(150);
    const items = await page.locator("[role=menuitem]:visible, [role=menu] button:visible:enabled").allInnerTexts();
    for (const n of items) if (WRITES.test(n.trim())) found.push(`write menu item: "${n.trim()}"`);
    await page.keyboard.press("Escape");
  }
  const cut = await page.evaluate(() => {
    const bad = document.documentElement.scrollWidth > document.documentElement.clientWidth + 1 ? ["the page scrolls sideways"] : [];
    for (const e of document.querySelector("main").querySelectorAll("*")) {
      const r = e.getBoundingClientRect();
      if (r.width && r.right > window.innerWidth + 1 && !e.children.length && !e.closest(".overflow-x-auto, .overflow-auto, .sr-only, nav, [role=tablist], pre")) bad.push(`cut off: ${String(e.textContent).slice(0, 40)}`);
    }
    return bad.slice(0, 3);
  });
  return found.concat(cut);
}

async function sweep(browser, width, part) {
  const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 } });
  await loginAs(ctx, FA);
  const page = await ctx.newPage();
  const problems = [];
  let at = "";
  page.on("response", (r) => { if (r.status() === 403 || r.status() >= 500) problems.push(`${width} ${at}: ${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`); });
  page.on("pageerror", (e) => problems.push(`${width} ${at}: page error ${e.message.slice(0, 120)}`));
  const visit = async (path) => {
    at = path;
    await page.goto(`${WEB}${path}`);
    await settled(page).catch(() => problems.push(`${width} ${path}: did not open`));
    if (new URL(page.url()).pathname !== path.split("?")[0]) problems.push(`${width} ${path}: sent to ${page.url()}`);
    for (const p of await look(page, width)) problems.push(`${width} ${path}: ${p}`);
  };
  await visit("/billing/my-work");
  // Their own menu, as it is on the screen (on a phone it is in the drawer).
  const links = await page.locator("aside nav a, aside a").evaluateAll((a) => [...new Set(a.map((x) => x.getAttribute("href")))].filter((h) => h && h.startsWith("/")));
  expect(links.length).toBeGreaterThanOrEqual(20);
  for (const href of links.filter((_, i) => i % 3 === part)) {
    if (href !== "/billing/my-work") await visit(href);
    const list = LISTS.find((l) => href === `/billing/${l}`);
    if (!list) continue;
    const r = await ctx.request.get(`${API}${list === "debit-notes" ? "/api/v1/tax" : "/billing"}/${list}?limit=1`, { headers: { authorization: `Bearer ${(await loginAs(ctx, FA)).access_token}` } });
    const body = await r.json().catch(() => null);
    const first = (Array.isArray(body) ? body : body?.items || body?.data || [])[0];
    if (first?.id) await visit(`/billing/${list}/${first.id}`);
  }
  await ctx.close();
  return problems;
}

for (const width of [1440, 390]) for (const part of [0, 1, 2]) {
  test(`every page of the Finance Approver's menu, ${width}, part ${part + 1}`, async ({ browser }) => {
    test.setTimeout(110_000);
    const problems = await sweep(browser, width, part);
    expect([...new Set(problems)]).toEqual([]);
  });
}
