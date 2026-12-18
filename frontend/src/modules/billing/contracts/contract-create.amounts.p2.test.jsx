import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import userEvent from "@testing-library/user-event";

// Part 2 (next release): contract wizard line money follows the customer's currency (unit price = money, overage rate = 4-decimal rate).

const m = vi.hoisted(() => ({ currency: "USD" }));
vi.mock("../../../service/billingService", () => ({
  contractApi: { create: vi.fn(), setItems: vi.fn(), activate: vi.fn() },
  customerApi: {
    search: () => Promise.resolve([{ id: 7, display_name: "Helix Biotech", email: "helix@example.com" }]),
    get: () => Promise.resolve({ id: 7, display_name: "Helix Biotech", email: "helix@example.com", currency: m.currency }),
  },
  productApi: { list: vi.fn().mockResolvedValue([]), get: vi.fn(), listCategories: vi.fn().mockResolvedValue([]) },
  pricingApi: { listByProduct: vi.fn().mockResolvedValue([]), resolvePrice: vi.fn().mockRejectedValue(new Error("none")) },
  settingsApi: { get: () => Promise.resolve({ contract_prefix: "CTR-", default_currency: "USD" }) },
  quoteApi: { list: vi.fn().mockResolvedValue([]), listItems: vi.fn().mockResolvedValue([]) },
}));
vi.mock("../../../components/billing-shared", async (importOriginal) => ({
  ...(await importOriginal()),
  ProductSelector: () => null,
  BulkProductPickerModal: ({ onAddSelected }) => (
    <button onClick={() => onAddSelected([{ id: 90, name: "Advisory retainer", product_type: "retainer", default_price: "100", quantity: 1, included_hours: 10 }])}>pick retainer</button>
  ),
}));

import ContractCreateWizardPage from "./contract-create";

const CASES = [["JPY", "1", "10.5", "10", /whole number for JPY/], ["GBP", "0.01", "1.005", "1.25", /at most 2 decimal places for GBP/], ["KWD", "0.001", "1.2345", "1.250", /at most 3 decimal places for KWD/]];
const next = () => fireEvent.click(screen.getByRole("button", { name: /^Next/ }));
const field = (label) => screen.getByText(label).parentElement.querySelector("input");

beforeEach(() => { cleanup(); });
afterEach(() => cleanup());

async function toLines(currency) {
  m.currency = currency;
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/billing/contracts/create"]}>
      <Routes>
        <Route path="/billing/contracts/create" element={<ContractCreateWizardPage />} />
        <Route path="/billing/contracts" element={<p>Contracts list</p>} />
      </Routes>
    </MemoryRouter>
  );
  await user.type(screen.getByLabelText(/search customer by name/i), "Helix");
  fireEvent.click(await screen.findByRole("button", { name: /Helix Biotech/ }));
  await screen.findByText(`helix@example.com • ${currency}`);
  next();
  fireEvent.change((await screen.findByText("Contract Name *")).parentElement.querySelector("input"), { target: { value: "Annual" } });
  next();
  await screen.findByText("Description");
}

describe.each(CASES)("contract line money in %s", (currency, step, tooFine, fine, message) => {
  it("unit price takes the currency's step; overage rate keeps the 4-decimal rate step", async () => {
    await toLines(currency);
    expect(field("Unit Price")).toHaveAttribute("step", step);
    expect(field("Unit Price")).toHaveAttribute("min", "0");
    fireEvent.click(screen.getByRole("button", { name: "pick retainer" }));
    await screen.findByText("Overage Rate");
    expect(field("Overage Rate")).toHaveAttribute("step", "0.0001");
  });

  it("Next is refused for too many decimals in the unit price, accepted for a valid one", async () => {
    await toLines(currency);
    fireEvent.change(field("Description"), { target: { value: "Licence" } });
    fireEvent.change(field("Unit Price"), { target: { value: tooFine } });
    next();
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(screen.getAllByText("Step 3 of 7").length).toBeGreaterThan(0);
    fireEvent.change(field("Unit Price"), { target: { value: fine } });
    next();
    await waitFor(() => expect(screen.getAllByText("Step 4 of 7").length).toBeGreaterThan(0));
    expect(screen.queryByText(message)).not.toBeInTheDocument();
  });

  it("an overage rate with more than 4 decimals is refused", async () => {
    await toLines(currency);
    fireEvent.change(field("Description"), { target: { value: "Licence" } });
    fireEvent.change(field("Unit Price"), { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: "pick retainer" }));
    await screen.findByText("Overage Rate");
    fireEvent.change(field("Overage Rate"), { target: { value: "1.23456" } });
    next();
    expect(await screen.findByText(/Overage rate can have at most 4 decimal places/)).toBeInTheDocument();
    expect(screen.getAllByText("Step 3 of 7").length).toBeGreaterThan(0);
    fireEvent.change(field("Overage Rate"), { target: { value: "0.0005" } });
    next();
    await waitFor(() => expect(screen.getAllByText("Step 4 of 7").length).toBeGreaterThan(0));
  });
});
