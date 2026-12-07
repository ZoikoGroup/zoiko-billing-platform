import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";

// Quotation Settings layout: three sections, a live number preview that
// matches the server, validation that blocks Save, and default validity saved.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) } }));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));

import QuotationSettingsPage, { renderQuoteNumber, validateQuotationSettings } from "./settings";

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue({ quote_prefix: "QOT-", quote_number_format: "PREFIX-{SEQ}", default_currency: "USD", quotation_extra_settings: { custom_flag: 1 } });
  m.update.mockResolvedValue({});
});
afterEach(() => cleanup());
const save = () => screen.getByRole("button", { name: /save changes/i });

describe("Quotation Settings layout", () => {
  it("groups settings into three sections with a number preview", async () => {
    render(<QuotationSettingsPage />);
    await screen.findByLabelText("Quote number prefix");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent))
      .toEqual(["Quotation numbering", "New quotation defaults", "Approval, acceptance and follow-up"]);
    expect(screen.getAllByText("QOT-00001").length).toBeGreaterThan(0);
    fireEvent.change(screen.getByLabelText("Quote number prefix"), { target: { value: "QT/" } });
    expect(screen.getAllByText("QT/00001").length).toBeGreaterThan(0);
  });

  it("invalid values block Save", async () => {
    render(<QuotationSettingsPage />);
    fireEvent.change(await screen.findByLabelText("Quote number prefix"), { target: { value: "Q T" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/spaces/);
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Quote number prefix"), { target: { value: "QT-" } });
    fireEvent.change(screen.getByLabelText("Default validity days"), { target: { value: "400" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/1 to 365/);
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Default validity days"), { target: { value: "14" } });
    expect(save()).toBeEnabled();
  });

  it("saves default validity and keeps other stored quotation keys", async () => {
    render(<QuotationSettingsPage />);
    fireEvent.change(await screen.findByLabelText("Default validity days"), { target: { value: "14" } });
    fireEvent.click(save());
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][0].quotation_extra_settings).toMatchObject({ default_validity_days: 14, custom_flag: 1 });
  });
});

describe("helpers", () => {
  it("render numbers like the server and validate", () => {
    const d = new Date(2026, 2, 5);
    expect(renderQuoteNumber("PREFIX-{YYYY}-{SEQ}", "QOT-", d)).toBe("QOT-2026-00001");
    expect(renderQuoteNumber("PREFIX-{YYYYMM}-{SEQ}", "Q-", d)).toBe("Q-202603-00001");
    expect(renderQuoteNumber("PREFIX-{MM}-{YYYY}-{SEQ}", "Q-", d)).toBe("Q-03-2026-00001");
    const ok = { quote_prefix: "Q-", quotation_extra_settings: { default_validity_days: "", discount_approval_threshold: "", expiry_reminder_days: "" } };
    expect(validateQuotationSettings(ok)).toEqual({});
    expect(validateQuotationSettings({ ...ok, quotation_extra_settings: { ...ok.quotation_extra_settings, discount_approval_threshold: "120", expiry_reminder_days: "0" } }))
      .toMatchObject({ threshold: expect.any(String), reminder: expect.any(String) });
  });
});
