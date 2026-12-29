import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Item 131: the wizard said "Working it out…" for as long as the server took, and nothing when the call failed.
const estimateInvoice = vi.fn();
vi.mock("../../../service/billingService", () => ({ governedTaxApi: { estimateInvoice: (...a) => estimateInvoice(...a) } }));
import { EstimateHeld, EstimateTotals, useTaxEstimate } from "./tax-estimate";

const ESTIMATE = { action: "estimated", totals: { tax_amount: 20, total_amount: 120 }, lines: [{ line_number: 1, rate: 20, tax_amount: 20 }] };
function Screen({ amount = 100 }) {
  const estimate = useTaxEstimate({ items: [{ unit_price: amount }] }, [0]);
  return <><EstimateTotals estimate={estimate} taxWord="VAT" format={(v) => `£${Number(v).toFixed(2)}`} /><EstimateHeld estimate={estimate} taxWord="VAT" /></>;
}
const pass = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const NOTE = "We couldn't work out the VAT yet. It will be calculated when you save.";
const noZero = () => expect(document.body.textContent).not.toMatch(/£0\.00/);

describe("VAT estimate before saving (131)", () => {
  beforeEach(() => { vi.useFakeTimers(); estimateInvoice.mockReset(); });
  afterEach(() => { cleanup(); vi.useRealTimers(); });

  it("shows the amounts, marked as an estimate, when the call succeeds", async () => {
    estimateInvoice.mockResolvedValue(ESTIMATE);
    render(<Screen />);
    expect(screen.getByTestId("governed-vat-note")).toHaveTextContent("Working it out…");
    await pass(500);
    expect(screen.getByTestId("governed-vat-note")).toHaveTextContent("VAT (estimate, confirmed when you save)£20.00");
    expect(screen.getByTestId("governed-total")).toHaveTextContent("Total (estimate)£120.00");
    await pass(10000);
    expect(screen.queryByTestId("estimate-unavailable")).toBeNull();
  });

  it("says why and offers Retry when the call fails; Retry asks again", async () => {
    estimateInvoice.mockRejectedValueOnce(new Error("Something went wrong")).mockResolvedValue(ESTIMATE);
    render(<Screen />);
    await pass(500);
    expect(screen.getByTestId("estimate-unavailable")).toHaveTextContent(NOTE);
    expect(document.body.textContent).not.toMatch(/Working it out/);
    noZero();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(screen.getByTestId("governed-vat-note")).toHaveTextContent("Working it out…");
    await pass(500);
    expect(screen.getByTestId("governed-total")).toHaveTextContent("£120.00");
    expect(estimateInvoice).toHaveBeenCalledTimes(2);
  });

  it("stops saying \"Working it out…\" after 5 seconds, and still shows an answer that comes late", async () => {
    let answer;
    estimateInvoice.mockReturnValue(new Promise((r) => { answer = r; }));
    render(<Screen />);
    await pass(4000);
    expect(screen.getByTestId("governed-vat-note")).toHaveTextContent("Working it out…");
    await pass(2000);
    expect(screen.getByTestId("estimate-unavailable")).toHaveTextContent(NOTE);
    expect(document.body.textContent).not.toMatch(/Working it out/);
    noZero();
    await act(async () => { answer(ESTIMATE); });
    expect(screen.getByTestId("governed-total")).toHaveTextContent("£120.00");
    expect(screen.queryByTestId("estimate-unavailable")).toBeNull();
  });

  it("new figures start again, and a late answer for the old ones is ignored", async () => {
    let old;
    estimateInvoice.mockReturnValueOnce(new Promise((r) => { old = r; })).mockReturnValue(new Promise(() => {}));
    const { rerender } = render(<Screen />);
    await pass(6000);
    rerender(<Screen amount={200} />);
    expect(screen.getByTestId("governed-vat-note")).toHaveTextContent("Working it out…");
    await act(async () => { old(ESTIMATE); });
    expect(screen.getByTestId("governed-total")).not.toHaveTextContent("£120.00");
  });

  it("says a tax provider works it out on save, without a Retry", async () => {
    estimateInvoice.mockResolvedValue({ action: "provider", totals: null, reason: "VAT comes from a tax provider and is worked out when you save." });
    render(<Screen />);
    await pass(500);
    expect(screen.getByTestId("estimate-later")).toHaveTextContent("comes from a tax provider");
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });
});
