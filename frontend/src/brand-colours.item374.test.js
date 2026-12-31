import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CHART_SERIES } from "./utils/chartColors";
import { markOf } from "./modules/my-actions/MyActionsPage";

/* Item 374: the brand's colours come from the logo, pass contrast, and pages use the tokens, never a raw hex. */

const css = readFileSync("src/index.css", "utf8");
const token = (name, from = css) => new RegExp(`--color-${name}:\\s*(#[0-9a-f]{6})`, "i").exec(from)?.[1].toLowerCase();
const darkCss = css.slice(css.indexOf(".dark body:has(.app-shell)"));
const lum = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
const WHITE = "#ffffff";

describe("tokens", () => {
  it("navy, blue and cyan are the logo's own", () => {
    expect([token("brand-navy"), token("brand-500"), token("brand-cyan")]).toEqual(["#08233f", "#0d80e5", "#03aad8"]);
  });
  it.each([
    ["button and link on white", "brand-600", WHITE], ["link on a hovered row", "brand-600", "brand-50"], ["icon chip", "brand-600", "brand-100"],
    ["button hover", "brand-700", WHITE], ["end of the gradient behind white text", "brand-cyan-strong", WHITE], ["navy text", "brand-navy", WHITE],
    ["navy text on a table header", "brand-navy", "table-head"],
  ])("%s passes 4.5:1", (_, fg, bg) => expect(contrast(token(fg), bg.startsWith("#") ? bg : token(bg))).toBeGreaterThanOrEqual(4.5));
  it.each([["slate-900"], ["slate-800"]])("dark mode: the light blue passes 4.5:1 on %s", (bg) => {
    expect(contrast(token("brand-300"), token(bg, darkCss))).toBeGreaterThanOrEqual(4.5);
  });
  it("chart blues and greys stand out from their background in both modes", () => {
    expect(contrast(token("chart-1"), WHITE)).toBeGreaterThanOrEqual(3);
    for (const n of [1, 2, 3]) expect(contrast(token(`chart-${n}`, darkCss), token("slate-900", darkCss))).toBeGreaterThanOrEqual(3);
  });
  it("status colours are what they were", () => {
    expect(["ready", "action", "overdue", "muted"].map((n) => token(`status-${n}`))).toEqual(["#10b981", "#f59e0b", "#ef4444", "#94a3b8"]);
  });
});

const PAGES = [
  "components/BillingShell.jsx", "components/TopBar.jsx", "components/CompanyMark.jsx", "components/billing-ui.jsx", "components/billing-shared.jsx",
  "components/saas-ui.jsx", "components/kpi-visuals.jsx", "utils/chartColors.js", "modules/billing/utils/KpiGrid.jsx", "modules/my-actions/MyActionsPage.jsx",
  "modules/tax-governance/OverviewParts.jsx", "modules/tax-governance/TaxGovernancePage.jsx",
  ...["DashboardPage", "DashboardInsights", "KpiCard", "RecentCustomersTable"].map((f) => `modules/organization-admin/${f}.jsx`),
  ...["contracts/dashboard", "dashboard/dashboard", "pricing/dashboard", "products/dashboard", "quotations/dashboard", "subscriptions/dashboard", "tax/dashboard",
    "customers/customer-dashboard", "invoicing/credit-note-dashboard", "invoicing/invoice-dashboard", "payments/collections-dashboard", "payments/collections-receivables",
    "payments/payment-dashboard", "payments/refund-dashboard", "payments/write-off-dashboard"].map((f) => `modules/billing/${f}.jsx`),
];

describe("pages", () => {
  it.each(PAGES)("%s has no raw hex colour", (file) => {
    expect(readFileSync(`src/${file}`, "utf8").match(/#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3})\b(?!\w)/gi) || []).toEqual([]);
  });
  it("charts start with the brand's blue, cyan and navy", () => {
    expect(CHART_SERIES.slice(0, 3)).toEqual(["var(--color-chart-1)", "var(--color-chart-2)", "var(--color-chart-3)"]);
  });
  it("an attention row's mark follows its own kind and group", () => {
    expect([{ kind: "alert", group: "do" }, { kind: "ready", group: "do" }, { kind: "setup", group: "do" }, { kind: "refund", group: "decide" }, { kind: "source", group: "do" }].map(markOf))
      .toEqual(["alert", "setup", "setup", "approval", "check"]);
  });
});
