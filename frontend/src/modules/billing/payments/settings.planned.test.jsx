import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Payments / Tax Settings: settings the backend applies stay editable; the
// ones nothing reads yet (and tax preferences, which wait for the global tax
// engine) are disabled and badged "Planned".

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) },
  taxApi: { list: () => Promise.resolve({ items: [] }) },
}));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));

import PaymentSettingsPage from "./settings";
import TaxSettingsPage from "../tax/settings";

afterEach(() => cleanup());
const field = (label) => screen.getByLabelText(label);

describe("Payments Settings planned vs applied", () => {
  it("keeps numbering, receipts, partial payments and refund policy editable", async () => {
    m.get.mockResolvedValue({ default_currency: "USD", payment_extra_settings: {} });
    render(<MemoryRouter><PaymentSettingsPage /></MemoryRouter>);
    expect(await screen.findByText("Payment Numbering Prefix")).toBeInTheDocument();

    for (const label of ["Auto-Generate Payment Numbers", "Enable Partial Payments", "Partial Payment Min %",
      "Refund Policy", "Enable Receipts", "Receipt Email Subject"]) {
      expect(field(label)).toBeEnabled();
    }
    // Settings nothing applied are gone, not labelled "Planned".
    for (const label of ["Default Payment Gateway", "Auto-Reconcile Payments", "Enable Dunning", "Require Credit Card"]) {
      expect(screen.queryByLabelText(label)).toBeNull();
    }
    expect(screen.queryByText(/Planned/i)).toBeNull();
    expect(screen.queryByText("Max Refund Period (Days)")).toBeNull();
    // Never-saved orgs: no refund limit, no minimum part payment (what the server applies).
    expect(field("Refund Policy")).toHaveValue("anytime");
    expect(field("Partial Payment Min %")).toHaveValue(0);
  });
});

describe("Tax Settings", () => {
  it("only the default tax rate remains; unapplied preferences are removed (no Planned labels)", async () => {
    m.get.mockResolvedValue({});
    render(<MemoryRouter><TaxSettingsPage /></MemoryRouter>);
    expect(await screen.findByText("Default Tax Rate")).toBeInTheDocument();
    expect(screen.queryByText(/Planned/i)).toBeNull();
    expect(screen.queryByLabelText("Auto Calculation")).toBeNull();
    expect(screen.queryByLabelText("Tax on Shipping")).toBeNull();
  });
});
