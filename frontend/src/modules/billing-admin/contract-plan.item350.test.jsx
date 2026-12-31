import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const m = vi.hoisted(() => ({ sub: vi.fn(), limits: vi.fn() }));
vi.mock("../billing/utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "INR", useCurrency: () => ({ baseCurrency: "INR", loading: false }) }));
vi.mock("../../service/platformSelfServiceApi", () => ({
  platformSelfServiceApi: {
    getWorkspaceUsage: () => Promise.resolve({ counters: [] }),
    getPlanLimits: (...a) => m.limits(...a),
    getAvailablePlans: () => Promise.resolve({ plans: [] }),
  },
  getZoikoSubscriptionCached: (...a) => m.sub(...a),
  invalidateZoikoSubscriptionCache: vi.fn(),
}));

import WorkspaceZoikoSubscriptionPage from "./WorkspaceZoikoSubscriptionPage";

const KEYS = ["billing.invoice.create", "billing.recurring.manage", "billing.usage_metering", "collections.dunning", "security.custom_roles"];
const LINE = "Limits are agreed in your contract. Contact your Zoiko representative to change them.";
const show = ({ plan = "enterprise", price = null, features = {}, customers = null, invoices = [], seats = null } = {}) => {
  m.sub.mockResolvedValue({
    account: { id: 1, status: "active" },
    subscription: { id: 1, status: "active", plan_code: plan, plan_name: plan === "enterprise" ? "Enterprise" : "Essentials", currency: "USD", price_amount: price, billing_interval: "monthly" },
    invoices, payments: [], quotes: [],
  });
  m.limits.mockResolvedValue({
    entitlements: [
      { key: "billing.customer.max", value: customers, value_type: "integer", current_usage: 3 },
      { key: "billing.invoice.monthly_limit", value: null, value_type: "integer", current_usage: 2 },
      { key: "currency.enabled.max", value: null, value_type: "integer" },
      { key: "audit.search_months", value: null, value_type: "integer" },
      { key: "billing.pricing_model_set", value: null, value_type: "set" },
      ...KEYS.map((key) => ({ key, value: features[key] ?? true, value_type: "boolean" })),
    ],
    seats: { used: 4, limit: seats },
  });
  render(<MemoryRouter><WorkspaceZoikoSubscriptionPage /></MemoryRouter>);
};
const section = async (title) => (await screen.findByRole("heading", { name: title })).closest("section");

beforeEach(() => vi.clearAllMocks());

describe("item 350: the subscription page on a contract", () => {
  it("shows one line instead of a box for every limit", async () => {
    show();
    const limits = await section("Plan Limits");
    expect(within(limits).getByText(LINE)).toBeInTheDocument();
    expect(limits).not.toHaveTextContent(/Per contract|No cap|Customers/);
  });

  it("still shows a limit the contract does put a number on", async () => {
    show({ customers: 500, seats: 40 });
    const limits = await section("Plan Limits");
    expect(within(limits).getByText("/ 500")).toBeInTheDocument();
    expect(within(limits).getByText("/ 40")).toBeInTheDocument();
    expect(limits).not.toHaveTextContent("Invoices per month");
  });

  it("ticks every included feature, and says so when the contract says No", async () => {
    show({ features: { "collections.dunning": false } });
    const included = await section("Included Features");
    expect(within(included).getAllByRole("img", { name: "Included" })).toHaveLength(4);
    expect(within(included).getByText("Dunning & collections").closest("li")).toHaveTextContent("(not in your contract)");
    expect(included).not.toHaveTextContent(/per contract/i);
    expect(within(included).getByText("Volume")).toBeInTheDocument();
    // the comparison table says the same about this contract
    const row = within(screen.getByTestId("compare-plans")).getByRole("rowheader", { name: "Dunning & collections" }).closest("tr");
    expect(within(within(row).getAllByRole("cell")[3]).getByLabelText("Not included")).toBeInTheDocument();
  });

  it("keeps the limit boxes on a normal plan", async () => {
    show({ plan: "essentials", price: "49.00", customers: 100, seats: 5, features: { "collections.dunning": false } });
    const limits = await section("Plan Limits");
    expect(within(limits).getByText("/ 100")).toBeInTheDocument();
    expect(screen.queryByText(LINE)).toBeNull();
    expect((await section("Included Features"))).toHaveTextContent("Dunning & collections (not on your plan)");
  });
});

describe("item 350: currency and empty states", () => {
  it("says the price is Zoiko's price to you, not the customers' currency", async () => {
    show({ plan: "essentials", price: "49.00", customers: 100 });
    expect(await screen.findByText("What Zoiko charges you. Your customers still pay you in INR.")).toBeInTheDocument();
    expect(screen.getByText(/These are Zoiko's prices to you, in USD, billed monthly/)).toBeInTheDocument();
  });

  it("uses one short row when there are no invoices and no payments", async () => {
    show();
    expect((await screen.findByText("No invoices yet.")).closest("p")).toHaveTextContent("No invoices yet. Zoiko's invoices to you will show here.");
    expect(screen.getByText("No payments yet.").closest("p")).toHaveTextContent("No payments yet. What you pay Zoiko will show here.");
  });
});
