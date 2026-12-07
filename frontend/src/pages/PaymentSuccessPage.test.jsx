import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const { publicPlatformInvoiceApi, invalidate } = vi.hoisted(() => ({
  publicPlatformInvoiceApi: { getView: vi.fn(), confirm: vi.fn() },
  invalidate: vi.fn(),
}));
vi.mock("../service/platformPublicService", () => ({ publicPlatformInvoiceApi }));
vi.mock("../service/platformSelfServiceApi", () => ({ invalidateZoikoSubscriptionCache: invalidate }));

import PaymentSuccessPage from "./PaymentSuccessPage";

const renderAt = (url) =>
  render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/platform-invoice/:token/success" element={<PaymentSuccessPage />} />
      </Routes>
    </MemoryRouter>,
  );

const PAID = { invoice_number: "PINV-1", status: "paid", balance_due: "0", total_amount: "49", currency: "USD" };

beforeEach(() => vi.clearAllMocks());

describe("PaymentSuccessPage", () => {
  it("confirms the returned Stripe session before reading the invoice", async () => {
    const order = [];
    publicPlatformInvoiceApi.confirm.mockImplementation(async () => { order.push("confirm"); return { status: "paid" }; });
    publicPlatformInvoiceApi.getView.mockImplementation(async () => { order.push("view"); return PAID; });

    renderAt("/platform-invoice/tok_1/success?session_id=cs_test_abc");

    await waitFor(() => expect(screen.getByText("Payment Received")).toBeInTheDocument());
    expect(publicPlatformInvoiceApi.confirm).toHaveBeenCalledWith("tok_1", "cs_test_abc");
    expect(order).toEqual(["confirm", "view"]);
    expect(invalidate).toHaveBeenCalled();
  });

  it("still shows the result when confirmation fails (the webhook may settle it)", async () => {
    publicPlatformInvoiceApi.confirm.mockRejectedValue({ status: 502 });
    publicPlatformInvoiceApi.getView.mockResolvedValue(PAID);
    renderAt("/platform-invoice/tok_2/success?session_id=cs_test_def");
    await waitFor(() => expect(screen.getByText("Payment Received")).toBeInTheDocument());
  });

  it("without a session id it only polls the invoice", async () => {
    publicPlatformInvoiceApi.getView.mockResolvedValue(PAID);
    renderAt("/platform-invoice/tok_3/success");
    await waitFor(() => expect(screen.getByText("Payment Received")).toBeInTheDocument());
    expect(publicPlatformInvoiceApi.confirm).not.toHaveBeenCalled();
  });
});
