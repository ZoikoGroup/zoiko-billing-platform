import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// The Pricing dashboard must count the same plans as the Pricing Plans list:
// it asks for status "all" (the API default hides inactive plans), and its
// charts/KPIs cover every plan returned.

const m = vi.hoisted(() => ({
  pricingList: vi.fn(),
}));
vi.mock("../../../service/billingService", () => ({
  pricingApi: { list: (...a) => m.pricingList(...a), listTiers: vi.fn().mockResolvedValue([]) },
  productApi: { list: vi.fn().mockResolvedValue({ items: [] }) },
  subscriptionApi: { list: vi.fn().mockResolvedValue({ items: [] }) },
  currencyPricingApi: { list: vi.fn().mockResolvedValue({ items: [] }) },
  discountApi: { list: vi.fn().mockResolvedValue({ items: [] }) },
}));
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "",
  useCurrency: () => ({ formatCurrency: (v) => `₹${v}`, baseCurrency: "INR", formatDisplayCurrency: (v) => `₹${v}` }),
}));
if (typeof global.ResizeObserver === "undefined") global.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };

import PricingDashboard from "./dashboard";

const plan = (id, over) => ({ id, name: `Plan ${id}`, product_id: id, pricing_model: "flat", billing_period: "monthly", unit_price: "100", currency: "INR",
  is_active: true, effective_from: "2026-01-01", effective_to: null, created_at: "2026-02-01T00:00:00", ...over });

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

describe("Pricing dashboard counts every plan", () => {
  it("requests status=all and shows all 4 plans (1 active, 3 inactive)", async () => {
    m.pricingList.mockResolvedValue({ items: [plan(1), plan(2, { is_active: false }), plan(3, { is_active: false, pricing_model: "tiered" }), plan(4, { is_active: false })], total: 4 });
    render(<MemoryRouter><PricingDashboard /></MemoryRouter>);
    await waitFor(() => expect(m.pricingList).toHaveBeenCalled());
    expect(m.pricingList).toHaveBeenCalledWith(expect.objectContaining({ status: "all" }));
    const card = (await screen.findByText("Pricing Plans")).closest("div");
    await waitFor(() => expect(card.parentElement.textContent).toMatch(/4/));
  });
});
