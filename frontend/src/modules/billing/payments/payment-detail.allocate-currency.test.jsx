import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R2-15 follow-up: the allocate amount cap on payment-detail.jsx must use the payment currency's decimals
// (JPY 0, GBP 2, KWD 3), not toFixed(2), and must not show binary float noise.

const mockGetPayment = vi.fn();
const mockListAllocations = vi.fn();
const mockAllocate = vi.fn();
const mockInvoiceList = vi.fn();

vi.mock("../../../service/billingService", () => ({
  paymentApi: {
    get: (...args) => mockGetPayment(...args),
    listAllocations: (...args) => mockListAllocations(...args),
    listAttempts: () => Promise.resolve({ attempts: [] }),
    deleteAllocation: vi.fn(),
    reconcile: vi.fn(),
    updateStatus: vi.fn(),
    allocate: (...args) => mockAllocate(...args),
  },
  invoiceApi: {
    get: () => Promise.resolve(null),
    list: (...args) => mockInvoiceList(...args),
  },
  customerApi: { get: () => Promise.resolve(null) },
  auditApi: { list: () => Promise.resolve([]) },
  refundApi: {
    list: () => Promise.resolve([]),
    create: vi.fn(),
    submit: vi.fn(),
  },
}));

vi.mock("react-router-dom", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, useParams: () => ({ id: "15" }), useNavigate: () => vi.fn() };
});

import PaymentDetailPage from "./payment-detail";

async function loadPage({ currency, amount, allocated }) {
  mockGetPayment.mockResolvedValue({
    id: 15,
    payment_number: "PAY-0015",
    status: "cleared",
    amount,
    currency,
    customer_id: 3,
  });
  mockListAllocations.mockResolvedValue([
    { id: 77, invoice_id: 21, invoice_number: "INV-0021", amount: allocated, status: "completed" },
  ]);
  mockInvoiceList.mockResolvedValue([
    { id: 5, invoice_number: "INV-0005", total_amount: 50, balance_due: 50 },
  ]);
  render(
    <MemoryRouter>
      <PaymentDetailPage />
    </MemoryRouter>
  );
  await screen.findByRole("heading", { name: "Payment PAY-0015" });
  fireEvent.click(screen.getByRole("button", { name: /Allocation/ }));
  return screen.findByRole("spinbutton");
}

beforeEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("PaymentDetailPage allocate amount cap uses the currency decimals", () => {
  it("KWD: 10.001 paid, 10.000 allocated leaves exactly 0.001 and the cap, step and min are 0.001", async () => {
    // 10.001 - 10 in binary floating point is 0.0009999999999994543: the cap must still read 0.001.
    const input = await loadPage({ currency: "KWD", amount: 10.001, allocated: 10 });
    expect(input.getAttribute("max")).toBe("0.001");
    expect(input.getAttribute("step")).toBe("0.001");
    expect(input.getAttribute("min")).toBe("0.001");
  });

  it("KWD: the last 0.001 of a balance can be allocated (no 'cannot exceed' error)", async () => {
    mockAllocate.mockResolvedValue({});
    const input = await loadPage({ currency: "KWD", amount: 10.001, allocated: 10 });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "5" } });
    fireEvent.change(input, { target: { value: "0.001" } });
    fireEvent.click(screen.getByRole("button", { name: /^Allocate$/ }));
    await waitFor(() => expect(mockAllocate).toHaveBeenCalledWith("15", { invoice_id: 5, amount: 0.001 }));
    expect(screen.queryByText(/cannot exceed/i)).toBeNull();
  });

  it("KWD: an amount above the remaining 0.001 is still refused", async () => {
    const input = await loadPage({ currency: "KWD", amount: 10.001, allocated: 10 });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "5" } });
    fireEvent.change(input, { target: { value: "0.002" } });
    fireEvent.click(screen.getByRole("button", { name: /^Allocate$/ }));
    expect(await screen.findByText(/cannot exceed/i)).toBeTruthy();
    expect(mockAllocate).not.toHaveBeenCalled();
  });

  it("GBP: a float remainder of 0.0000000001 is rounded to zero BEFORE the panel check, so no Allocate panel", async () => {
    // 100.0000000001 paid, 100 allocated: the raw remainder (about 1e-10) is above 0 but below one penny.
    mockGetPayment.mockResolvedValue({
      id: 15, payment_number: "PAY-0015", status: "cleared", amount: 100.0000000001, currency: "GBP", customer_id: 3,
    });
    mockListAllocations.mockResolvedValue([
      { id: 77, invoice_id: 21, invoice_number: "INV-0021", amount: 100, status: "completed" },
    ]);
    mockInvoiceList.mockResolvedValue([{ id: 5, invoice_number: "INV-0005", total_amount: 50, balance_due: 50 }]);
    render(<MemoryRouter><PaymentDetailPage /></MemoryRouter>);
    await screen.findByRole("heading", { name: "Payment PAY-0015" });
    fireEvent.click(screen.getByRole("button", { name: /Allocation/ }));
    await screen.findByText(/INV-0021/);
    expect(screen.queryByText(/Allocate Unallocated/)).toBeNull();
    expect(screen.queryByRole("spinbutton")).toBeNull();
  });

  it("GBP: a real remainder of one penny does show the panel", async () => {
    const input = await loadPage({ currency: "GBP", amount: 100.01, allocated: 100 });
    expect(input.getAttribute("max")).toBe("0.01");
    expect(screen.getByText(/Allocate Unallocated/)).toBeTruthy();
  });

  it("GBP stays at 2 decimals (cap 0.30, step 0.01) and JPY at whole units (cap 3, step 1)", async () => {
    const gbp = await loadPage({ currency: "GBP", amount: 10.3, allocated: 10 });
    expect(gbp.getAttribute("max")).toBe("0.30");
    expect(gbp.getAttribute("step")).toBe("0.01");
    cleanup();
    const jpy = await loadPage({ currency: "JPY", amount: 103, allocated: 100 });
    expect(jpy.getAttribute("max")).toBe("3");
    expect(jpy.getAttribute("step")).toBe("1");
  });
});
