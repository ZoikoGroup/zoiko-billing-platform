import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R3-3: a fixed-discount rule's value is money in the organization's currency; a percentage is not.

const m = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), currency: "KWD" }));
vi.mock("../../../service/billingService", () => ({
  pricingRuleApi: { list: (...a) => m.list(...a), create: (...a) => m.create(...a), update: vi.fn(), deactivate: vi.fn(), activate: vi.fn() },
}));
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "", useCurrency: () => ({ baseCurrency: m.currency }) }));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));

import PricingRulesPage, { validateRuleContract } from "./pricing-rules";

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue({ items: [], total: 0, page: 1, per_page: 20, pages: 1 });
  m.create.mockResolvedValue({ id: 2 });
});
afterEach(() => cleanup());

async function openCreate(currency, ruleType) {
  m.currency = currency;
  render(<MemoryRouter><PricingRulesPage /></MemoryRouter>);
  fireEvent.click((await screen.findAllByRole("button", { name: /create rule/i }))[0]);
  fireEvent.change(await screen.findByLabelText(/^Name/), { target: { value: "Rule X" } });
  fireEvent.change(screen.getByLabelText(/^Code/), { target: { value: "RX" } });
  fireEvent.change(document.getElementById("rule-type"), { target: { value: ruleType } });
}
const create = () => fireEvent.click(screen.getAllByRole("button", { name: /create rule/i }).at(-1));

describe.each([["KWD", "0.001", "1.2345", "1.250"], ["JPY", "1", "10.5", "10"], ["GBP", "0.01", "1.005", "1.25"]])("fixed discount in %s", (currency, step, tooFine, fine) => {
  it(`uses step ${step}`, async () => {
    await openCreate(currency, "fixed_discount");
    expect(document.getElementById("rule-value")).toHaveAttribute("step", step);
  });

  it("refuses too many decimals and sends a valid amount", async () => {
    await openCreate(currency, "fixed_discount");
    fireEvent.change(document.getElementById("rule-value"), { target: { value: tooFine } });
    create();
    expect(await screen.findByRole("alert")).toHaveTextContent(new RegExp(`A fixed discount .* for ${currency}`));
    expect(m.create).not.toHaveBeenCalled();
    fireEvent.change(document.getElementById("rule-value"), { target: { value: fine } });
    create();
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0]).toMatchObject({ rule_type: "fixed_discount", value: Number(fine) });
  });
});

it("a percentage discount keeps step 0.01 in every currency", async () => {
  await openCreate("JPY", "percentage_discount");
  expect(document.getElementById("rule-value")).toHaveAttribute("step", "0.01");
  expect(validateRuleContract({ rule_type: "percentage_discount", scope: "global", value: "12.5" }, "JPY")).toBeNull();
});
