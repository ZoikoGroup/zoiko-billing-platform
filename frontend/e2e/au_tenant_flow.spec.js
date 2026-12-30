// The Australian tenant flow in a real browser, at 1440 (testing round, 30 Dec 2026), with screenshots in
// docs/ux/screenshots/au-tenant-flow/. LOCAL throw-away PostgreSQL only: the AMAZONS seed of
// backend/tests/privacy/test_au_tenant_end_to_end.py (`build`), see docs/tax/AU_TENANT_FLOW_TEST.md.
import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { WEB, loginAs } from "./helpers.js";

const API = process.env.E2E_API_URL || "http://127.0.0.1:8021";
const SHOTS = process.env.AU_SHOTS_DIR || fileURLToPath(new URL("../../docs/ux/screenshots/au-tenant-flow/", import.meta.url));
mkdirSync(SHOTS, { recursive: true });
const ADMIN = "admin@example.com", FINANCE = "finance@example.com";
const DAY = new Date().toLocaleDateString("en-CA");
test.use({ viewport: { width: 1440, height: 900 }, trace: "off" });

const shot = (page, name) => page.screenshot({ path: `${SHOTS}${name}.png` });
const settle = async (page) => { await page.waitForLoadState("networkidle", { timeout: 3000 }).catch(() => {}); await page.waitForTimeout(500); };
async function open(page, path) { await page.goto(`${WEB}${path}`); await settle(page); }

async function as(context, who) {
  const { access_token: token } = await loginAs(context, who);
  return async (method, path, data) => {
    const r = await context.request.fetch(`${API}${path}`, { method, data, headers: { authorization: `Bearer ${token}` } });
    expect(r.ok(), `${method} ${path}: ${r.status()} ${await r.text()}`).toBe(true);
    return r.json();
  };
}

async function world(call) {
  const customers = (await call("GET", "/billing/customers?page_size=50")).items;
  const products = (await call("GET", "/billing/products?page_size=50")).items;
  const companies = (await call("GET", "/api/v1/tax/legal-entities")).items;
  const by = (list, key, value) => list.find((x) => x[key] === value).id;
  return { customer: (n) => by(customers, "company_name", n), product: (n) => by(products, "name", n), company: (c) => by(companies, "entity_code", c) };
}

async function draft(call, w, customer, product = "SaaS Plan", company = "AU1", rate = "0") {
  const inv = await call("POST", "/billing/invoices", { customer_id: w.customer(customer), issue_date: DAY, tax_date: DAY, due_date: DAY, currency: "AUD",
    seller_entity_id: w.company(company) });
  await call("PUT", `/billing/invoices/${inv.id}/items`, { items: [{ line_number: 1, product_id: w.product(product), description: product, unit_price: "200.00",
    quantity: "1", tax_percentage: rate, price_source: "negotiated" }] });
  await call("POST", `/api/v1/tax/invoices/${inv.id}/ensure-quote`);
  return inv.id;
}

test("1 setup, companies and customers", async ({ page, context }) => {
  const call = await as(context, ADMIN), w = await world(call);
  await open(page, `/billing/tax/governance/country-setup?country=AU&entity=${w.company("AU1")}`);
  await shot(page, "01-setup-au1");
  await open(page, `/billing/tax/governance/country-setup?country=AU&entity=${w.company("AU2")}`);
  await shot(page, "02-setup-au2-manual");
  await open(page, "/billing/tax/governance/entities");
  await shot(page, "03-companies");
  await open(page, "/billing/customers");
  await expect(page.getByText("Test customer Auckland 2 Ltd").first()).toBeVisible();
  await shot(page, "04-customers");
});

test("2 an invoice made in the wizard, issued at 10%", async ({ page, context }) => {
  await as(context, ADMIN);
  await open(page, "/billing/invoices/create");
  await page.getByLabel(/search customer/i).fill("Melbourne Ltd");
  await page.getByRole("option", { name: /Test customer Melbourne Ltd/ }).first().click();
  await settle(page);
  const next = async () => { await page.getByRole("button", { name: "Next", exact: true }).click(); await settle(page); };
  await next();
  await expect(page.getByLabel("Issuing company")).toHaveValue(/\d+/);
  await shot(page, "05-wizard-details");
  await next();
  await page.getByPlaceholder(/search products to add/i).fill("SaaS");
  await page.getByText("SaaS Plan", { exact: true }).first().click();
  await page.getByRole("button", { name: "Add Selected" }).click();
  await settle(page);
  await expect(page.getByLabel("Description for item 1")).toHaveValue(/SaaS Plan/);
  if (Number(await page.getByLabel("Unit price for item 1").inputValue()) !== 200) await page.getByLabel("Unit price for item 1").fill("200");
  await settle(page);
  await shot(page, "06-wizard-line");
  await next();
  await shot(page, "07-wizard-taxes");
  await next();
  await next();
  await shot(page, "08-wizard-preview");
  await expect(page.locator("main")).toContainText("220.00");
  await next();
  const saved = page.waitForResponse((r) => /\/billing\/invoices$/.test(r.url()) && r.request().method() === "POST");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  const id = (await (await saved).json()).id;
  await settle(page);
  await open(page, `/billing/invoices/${id}`);
  await page.getByRole("button", { name: "Finalize", exact: true }).first().click();
  await settle(page);
  const sure = page.getByRole("dialog").getByRole("button", { name: /issue invoice/i });
  if (await sure.count()) { await shot(page, "09-finalize-dialog"); await sure.first().click(); await settle(page); }
  await open(page, `/billing/invoices/${id}`);
  await expect(page.locator("main")).toContainText("A$220.00");
  await expect(page.locator("main")).toContainText("Sent");
  await shot(page, "09-issued");
});

test("3 an adjustment note: asked for, approved by the Finance Approver, issued", async ({ browser, context, page }) => {
  const call = await as(context, ADMIN), w = await world(call);
  const id = await draft(call, w, "Test consumer Melbourne", "Setup fee");
  await call("POST", `/billing/invoices/${id}/finalize`);
  await open(page, `/billing/invoices/${id}`);
  await page.getByRole("button", { name: /credit note/i }).first().click();
  const box = page.getByRole("dialog").last();
  await expect(box.getByTestId("credit-invoice")).toBeVisible();
  await settle(page);
  await box.getByLabel(/reason/i).first().fill("Service cancelled early");
  await shot(page, "11-credit-form");
  await box.getByRole("button", { name: /review/i }).last().click();
  await expect(box.getByTestId("credit-review")).toBeVisible();
  await settle(page);
  await shot(page, "12-credit-review");
  const made = page.waitForResponse((r) => /credit-notes$/.test(r.url()) && r.request().method() === "POST");
  await box.getByRole("button", { name: "Submit for approval" }).click();
  const note = (await (await made).json()).credit_note_id;
  await settle(page);
  await shot(page, "13-credit-submitted");
  const other = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await loginAs(other, FINANCE);
  const fin = await other.newPage();
  await open(fin, "/billing/approvals");
  await expect(fin.locator("main")).toContainText("Test consumer Melbourne");
  await shot(fin, "14-finance-approvals");
  await open(fin, `/billing/credit-notes/${note}`);
  await fin.getByRole("button", { name: /^approve/i }).first().click();
  await settle(fin);
  const ask = fin.getByRole("dialog").last();
  await ask.locator("textarea").first().fill("Checked against the contract");
  await shot(fin, "15-approve-dialog");
  await ask.getByRole("button", { name: /approve/i }).last().click();
  await settle(fin);
  await other.close();
  await open(page, `/billing/credit-notes/${note}`);
  await shot(page, "16-credit-approved");
  await page.getByRole("button", { name: /issue/i }).first().click();
  await settle(page);
  const sure = page.getByRole("dialog").getByRole("button", { name: /issue|confirm/i });
  if (await sure.count()) { await sure.last().click(); await settle(page); }
  await open(page, `/billing/credit-notes/${note}`);
  await expect(page.locator("main")).toContainText("A$220.00");
  await shot(page, "17-credit-issued");
});

const HELD = [["auckland-2", "Test customer Auckland 2 Ltd"], ["auckland-import", "Test customer Auckland Ltd"], ["norfolk", "Test customer Norfolk Ltd"],
  ["christmas-island", "Test customer Christmas Island"], ["no-country", "Test customer No country"], ["unconfirmed", "Test customer Unconfirmed"]];
// The held message does not name the customer, so one picture per message is enough: the others would be the same file.
const PICTURED = ["auckland-2", "norfolk", "unconfirmed"];
for (const [slug, name] of HELD) {
  test(`4 held: ${slug}`, async ({ page, context }) => {
    const call = await as(context, ADMIN), w = await world(call);
    const id = await draft(call, w, name);
    await open(page, `/billing/invoices/${id}`);
    await page.getByRole("button", { name: "Recalculate", exact: true }).first().click();
    await settle(page);
    await expect(page.locator("main")).toContainText("Not determined");
    await page.getByText("Issuing is blocked").first().evaluate((e) => e.scrollIntoView({ block: "center" }));
    if (PICTURED.includes(slug)) await shot(page, `10-held-${slug}`);
    await page.getByRole("button", { name: "Finalize", exact: true }).first().click();
    await settle(page);
    const sure = page.getByRole("dialog").getByRole("button", { name: /issue invoice/i });
    if (await sure.count()) { await sure.first().click(); await settle(page); }
    expect((await call("GET", `/billing/invoices/${id}`)).status.toLowerCase()).toBe("draft");
  });
}

test("6 an AU2 invoice on manual tax", async ({ page, context }) => {
  const call = await as(context, ADMIN), w = await world(call);
  const id = await draft(call, w, "Test customer Melbourne Ltd", "SaaS Plan", "AU2", "10");
  await call("POST", `/billing/invoices/${id}/finalize`);
  await open(page, `/billing/invoices/${id}`);
  await shot(page, "20-au2-invoice");
});
