import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import userEvent from "@testing-library/user-event";

// Part 2 (next release): the subscription setup fee follows the customer's currency; Continue is refused on too many decimals.

const m = vi.hoisted(() => ({ create: vi.fn(), listPlans: vi.fn(), customerList: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  subscriptionApi: { create: (...a) => m.create(...a), listPlans: (...a) => m.listPlans(...a) },
  contractApi: { get: vi.fn(), list: vi.fn().mockResolvedValue([]) },
  customerApi: { get: vi.fn(), list: (...a) => m.customerList(...a) },
}));
vi.mock("../../../service/billingConfigCache", async () => ({
  ...(await vi.importActual("../../../service/billingConfigCache")),
  loadGlobalBillingConfig: () => Promise.resolve({ subscription_prefix: "SUB-" }),
}));

import CreateSubscriptionWizardPage from "./subscription-create";

const CASES = [["JPY", "1", "10.5", "10", /whole number for JPY/], ["GBP", "0.01", "1.005", "1.25", /at most 2 decimal places for GBP/], ["KWD", "0.001", "1.2345", "1.250", /at most 3 decimal places for KWD/]];
const cont = () => fireEvent.click(screen.getByRole("button", { name: "Continue" }));
const setupFee = () => screen.getByText("Setup Fee").parentElement.querySelector("input");

beforeEach(() => { cleanup(); vi.clearAllMocks(); m.create.mockResolvedValue({ id: 55 }); });
afterEach(() => cleanup());

async function toPlanStep(currency) {
  m.customerList.mockResolvedValue([{ id: 7, display_name: "Helix Biotech", email: "helix@example.com", currency }]);
  m.listPlans.mockResolvedValue([{ id: 3, plan_name: "Growth", billing_period: "monthly", unit_price: 99, is_active: true, currency }]);
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/billing/subscriptions/create"]}>
      <Routes>
        <Route path="/billing/subscriptions/create" element={<CreateSubscriptionWizardPage />} />
        <Route path="/billing/subscriptions/:id" element={<p>Subscription detail</p>} />
      </Routes>
    </MemoryRouter>
  );
  fireEvent.click(screen.getByRole("button", { name: /Direct Creation/ }));
  await user.type(screen.getByPlaceholderText(/search customers by name or email/i), "Helix");
  fireEvent.click(await screen.findByRole("button", { name: /Helix Biotech/ }));
  await screen.findByText(/helix@example.com/);
  cont(); cont();
  fireEvent.click(await screen.findByRole("button", { name: /Growth/ }));
  await screen.findByText("Setup Fee");
}

describe.each(CASES)("subscription setup fee in %s", (currency, step, tooFine, fine, message) => {
  it("takes its step and minimum from the customer's currency", async () => {
    await toPlanStep(currency);
    expect(setupFee()).toHaveAttribute("step", step);
    expect(setupFee()).toHaveAttribute("min", "0");
  });

  it("Continue is refused with the message for too many decimals; a valid fee moves on and is sent", async () => {
    await toPlanStep(currency);
    fireEvent.change(setupFee(), { target: { value: tooFine } });
    cont();
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(screen.getAllByText("Step 3 of 4").length).toBeGreaterThan(0);
    fireEvent.change(setupFee(), { target: { value: fine } });
    cont();
    await screen.findByText(/Review & Create Subscription/);
    fireEvent.click(screen.getByRole("button", { name: "Create Subscription" }));
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0]).toMatchObject({ setup_fee: Number(fine) });
  });

  it("nothing is created while the fee is refused", async () => {
    await toPlanStep(currency);
    fireEvent.change(setupFee(), { target: { value: tooFine } });
    cont();
    await screen.findByText(message);
    expect(m.create).not.toHaveBeenCalled();
  });
});
