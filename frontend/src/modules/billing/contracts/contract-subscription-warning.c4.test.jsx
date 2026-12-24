import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter, Routes, Route, useLocation } from "react-router-dom";
import userEvent from "@testing-library/user-event";

// UK Part C, C4: when a contract is activated the server says whether its subscription was created and why not
// (or that a UK VAT seller's contract has no lines, so no VAT would be billed). That used to go only to the server
// log; the contract screens now show it.

const m = vi.hoisted(() => ({
  create: vi.fn(), setItems: vi.fn(), activate: vi.fn(), get: vi.fn(), getItems: vi.fn(), update: vi.fn(),
  config: { discount_before_tax: false },
}));
vi.mock("../../../service/billingService", () => ({
  contractApi: {
    create: (...a) => m.create(...a), setItems: (...a) => m.setItems(...a), activate: (...a) => m.activate(...a),
    get: (...a) => m.get(...a), getItems: (...a) => m.getItems(...a), update: (...a) => m.update(...a),
    createAmendment: vi.fn(), listAmendments: vi.fn().mockResolvedValue([]),
  },
  customerApi: {
    search: () => Promise.resolve([{ id: 7, display_name: "Helix Biotech", email: "helix@example.com" }]),
    get: () => Promise.resolve({ id: 7, display_name: "Helix Biotech", email: "helix@example.com", currency: "GBP" }),
  },
  productApi: { list: vi.fn().mockResolvedValue([]), get: vi.fn(), listCategories: vi.fn().mockResolvedValue([]) },
  pricingApi: { listByProduct: vi.fn().mockResolvedValue([]), resolvePrice: vi.fn().mockRejectedValue(new Error("none")) },
  settingsApi: { get: () => Promise.resolve({ contract_prefix: "CTR-", default_currency: "GBP" }) },
  quoteApi: { list: vi.fn().mockResolvedValue([]), listItems: vi.fn().mockResolvedValue([]) },
  invoiceApi: { list: vi.fn().mockResolvedValue([]) },
  subscriptionApi: { list: vi.fn().mockResolvedValue([]) },
  auditApi: { list: vi.fn().mockResolvedValue([]) },
}));
vi.mock("../../../service/billingConfigCache", async (importOriginal) => ({
  ...(await importOriginal()),
  loadGlobalBillingConfig: () => Promise.resolve(m.config),
}));
vi.mock("../../../components/billing-shared", async (importOriginal) => ({
  ...(await importOriginal()),
  ProductSelector: () => null,
  BulkProductPickerModal: () => null,
}));

import ContractCreateWizardPage from "./contract-create";
import ContractDetailPage from "./contract-detail";

const FAILED = "The contract is active, but its subscription could not be created, so it will not be billed automatically.";

beforeEach(() => {
  vi.clearAllMocks();
  m.config = { discount_before_tax: false };
  m.create.mockResolvedValue({ id: 31 });
  m.setItems.mockResolvedValue({});
  m.getItems.mockResolvedValue([]);
  m.get.mockResolvedValue({ id: 5, contract_name: "Acme MSA", contract_number: "CTR-0005", status: "draft",
    start_date: "2026-01-01", currency: "GBP", discount_percentage: "0", value: "120.00", customer_id: 7 });
});
afterEach(() => cleanup());

function renderDetail(state) {
  render(
    <MemoryRouter initialEntries={[{ pathname: "/billing/contracts/5", state }]}>
      <Routes><Route path="/billing/contracts/:id" element={<ContractDetailPage />} /></Routes>
    </MemoryRouter>
  );
}

describe("contract detail: activation", () => {
  it("shows why no subscription was created", async () => {
    m.activate.mockResolvedValue({ id: 5, status: "active", subscription_created: false, subscription_warning: FAILED });
    renderDetail();
    fireEvent.click(await screen.findByRole("button", { name: /Activate Contract/ }));
    await waitFor(() => expect(m.activate).toHaveBeenCalledWith("5"));
    expect((await screen.findByTestId("subscription-warning")).textContent).toContain("could not be created");
  });

  it("shows nothing when the subscription was created without a problem", async () => {
    m.activate.mockResolvedValue({ id: 5, status: "active", subscription_created: true, subscription_warning: null });
    renderDetail();
    fireEvent.click(await screen.findByRole("button", { name: /Activate Contract/ }));
    await waitFor(() => expect(m.activate).toHaveBeenCalled());
    await waitFor(() => expect(m.get.mock.calls.length).toBeGreaterThan(1));
    expect(screen.queryByTestId("subscription-warning")).toBeNull();
  });

  it("shows the warning handed over by the create screen", async () => {
    renderDetail({ subscriptionWarning: "This contract has no line items ... VAT" });
    expect((await screen.findByTestId("subscription-warning")).textContent).toContain("no line items");
  });
});

function Landing() {
  const loc = useLocation();
  return <p data-testid="landing">{loc.state?.subscriptionWarning || "no warning"}</p>;
}

async function createAndActivate() {
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/billing/contracts/create"]}>
      <Routes>
        <Route path="/billing/contracts/create" element={<ContractCreateWizardPage />} />
        <Route path="/billing/contracts/:id" element={<Landing />} />
        <Route path="/billing/contracts" element={<p>Contracts list</p>} />
      </Routes>
    </MemoryRouter>
  );
  const next = () => fireEvent.click(screen.getByRole("button", { name: /^Next/ }));
  await user.type(screen.getByLabelText(/search customer by name/i), "Helix");
  fireEvent.click(await screen.findByRole("button", { name: /Helix Biotech/ }));
  await screen.findByText("helix@example.com • GBP");
  next();
  fireEvent.change((await screen.findByText("Contract Name *")).parentElement.querySelector("input"), { target: { value: "Support" } });
  next();
  await screen.findByText("Description");
  const field = (label) => screen.getByText(label).parentElement.querySelector("input");
  fireEvent.change(field("Description"), { target: { value: "Support" } });
  fireEvent.change(field("Unit Price"), { target: { value: "100" } });
  next();
  await screen.findByTestId("contract-discount");
  next(); next(); next();
  fireEvent.click((await screen.findAllByRole("button", { name: /Save & Activate/ }))[0]);
  return screen.findByTestId("landing");
}

describe("contract create: Save & Activate", () => {
  it("carries the server's warning to the contract page", async () => {
    m.activate.mockResolvedValue({ id: 31, subscription_created: false, subscription_warning: FAILED });
    const landing = await createAndActivate();
    expect(m.activate).toHaveBeenCalledWith(31);
    expect(landing.textContent).toContain("could not be created");
  });

  it("carries nothing when there is no warning", async () => {
    m.activate.mockResolvedValue({ id: 31, subscription_created: true, subscription_warning: null });
    const landing = await createAndActivate();
    expect(landing.textContent).toBe("no warning");
  });
});
