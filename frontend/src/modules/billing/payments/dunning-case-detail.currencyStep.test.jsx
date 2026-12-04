import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import fs from "node:fs";
import path from "node:path";

// R3 follow-up 3: money inputs take their step from the currency (JPY 1, GBP 0.01, KWD 0.001), not a fixed 0.01.
let mockCurrency = "JPY";
vi.mock("../utils/CurrencyContext", async (importOriginal) => ({ ...(await importOriginal()), useCurrency: () => ({ baseCurrency: mockCurrency }) }));
vi.mock("../../../service/billingService", () => ({
  dunningApi: { getCase: () => Promise.resolve({ id: 8, status: "active", customer_id: 4, customer_name: "Acme", invoice_id: 21,
    total_overdue_amount: 300, days_overdue: 15, current_level: 1 }), getCaseTimeline: () => Promise.resolve({ entries: [] }),
    resolveCase: vi.fn(), escalateCase: vi.fn(), closeCase: vi.fn() },
  promiseToPayApi: { listByCustomer: () => Promise.resolve([]), create: vi.fn() },
}));
vi.mock("react-router-dom", async (importOriginal) => ({ ...(await importOriginal()), useParams: () => ({ id: "8" }) }));

import DunningCaseDetailPage from "./dunning-case-detail";

beforeEach(() => cleanup());

async function promiseAmountInput() {
  render(<MemoryRouter><DunningCaseDetailPage /></MemoryRouter>);
  await screen.findByRole("heading", { name: "Dunning Case #8" });
  fireEvent.click(screen.getByRole("button", { name: /Log Promise to Pay/i }));
  const dialog = await screen.findByRole("dialog", { name: "Log a Promise to Pay" });
  return within(dialog).getAllByRole("spinbutton")[0];
}

describe("promise-to-pay amount follows the currency", () => {
  it.each([["JPY", "1"], ["GBP", "0.01"], ["KWD", "0.001"]])("%s -> step %s", async (cur, step) => {
    mockCurrency = cur;
    const input = await promiseAmountInput();
    expect(input).toHaveAttribute("step", step);
  });
});

// Static guard: the money inputs fixed in this round must not go back to a hard-coded 0.01 step.
const SRC = path.resolve(__dirname, "../..");
const MONEY = [
  ["billing/contracts/contract-create.jsx", /unit_price|overage_rate/],
  ["billing/contracts/contract-edit.jsx", /unit_price/],
  ["billing/contracts/retainers.jsx", /unit_price/],
  ["billing/customers/customer-form-dialog.jsx", null],
  ["billing/customers/customer-profile.jsx", /credit_limit/],
  ["billing/customers/settings.jsx", /credit_limit|credit limit/i],
  ["billing/dashboard/settings.jsx", /late_payment_fee_flat/],
  ["billing/invoicing/create-invoice-wizard.jsx", /overage_rate|roundOff/],
  ["billing/invoicing/credit-notes.jsx", /applyForm\.amount/],
  ["billing/invoicing/settings.jsx", /late_payment_fee_flat/],
  ["billing/payments/collections-case-detail.jsx", /amountCollected/],
  ["billing/payments/dunning-case-detail.jsx", /promiseModal\.amount/],
  ["billing/payments/payment-list.jsx", /allocations\[0\]|gateway_fee/],
  ["billing/quotations/quotation-create.jsx", /overage_rate/],
  ["billing/quotations/quotation-list.jsx", /unit_price/],
  ["billing/subscriptions/subscription-create.jsx", /setup_fee/],
  ["billing/subscriptions/subscription-plans.jsx", null],
  ["super-admin/CommercialPlanVersionsPage.jsx", /price_amount/],
  ["super-admin/PlansPage.jsx", /price_amount/],
];
describe("no money input keeps a fixed 0.01 step", () => {
  it.each(MONEY)("%s", (file) => {
    const src = fs.readFileSync(path.join(SRC, file), "utf8");
    const bad = src.split("\n").filter((l) => /<input|<Input/.test(l) || /^\s*step=/.test(l))
      .filter((l) => /step=(?:"0\.01"|\{0\.01\})/.test(l));
    // percentages and quantities legitimately keep 0.01; every remaining hit must be one of those
    const money = bad.filter((l) => !/percentage|max="100"|max=\{100\}|quantity|testQty|default_discount|interest|penalty/i.test(l));
    expect(money).toEqual([]);
  });
});
