import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";

// The quotation Default Currency is stored but never applied (quotes use the
// customer's, else the organization's currency), so it must say so.

const m = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ settingsApi: { get: (...a) => m.get(...a), update: vi.fn() } }));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));

import QuotationSettingsPage from "./settings";

afterEach(() => cleanup());

describe("Quotation Settings: Default Currency", () => {
  it("is labelled Planned and disabled", async () => {
    m.get.mockResolvedValue({ quote_prefix: "QT-", default_currency: "INR" });
    render(<QuotationSettingsPage />);
    const select = await screen.findByLabelText("Default quotation currency");
    expect(select).toBeDisabled();
    expect(screen.getAllByText(/Planned/i).length).toBeGreaterThan(0);
  });
});
