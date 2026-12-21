import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Part 2: Billing Configuration money amounts (fixed late fee, flat penalty) follow the base currency.

const m = vi.hoisted(() => ({ getConfig: vi.fn(), updateConfig: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: {
    getConfig: (...a) => m.getConfig(...a), updateConfig: (...a) => m.updateConfig(...a),
    getExchangeRates: () => Promise.resolve(null), refreshExchangeRates: () => Promise.resolve(null),
    validateConfig: () => Promise.resolve({}), getHealth: () => Promise.resolve({}),
    listEmailTemplates: () => Promise.resolve([]), getNumberingDiagnostics: () => Promise.resolve({}),
    getTaxDiagnostics: () => Promise.resolve({}), getExchangeRateDiagnostics: () => Promise.resolve({}),
    testSmtp: () => Promise.resolve({}), previewEmailTemplate: () => Promise.resolve({}), validateFull: () => Promise.resolve({}),
  },
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));
if (typeof HTMLElement !== "undefined") {
  HTMLElement.prototype.scrollIntoView = HTMLElement.prototype.scrollIntoView || function noop() {};
  HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};
}

import BillingSettingsPage from "./settings";

beforeEach(() => { vi.clearAllMocks(); m.updateConfig.mockResolvedValue({}); });
afterEach(() => cleanup());

const open = async (currency, extra = {}) => {
  m.getConfig.mockResolvedValue({ company_name: "Acme", base_currency: currency, default_currency: currency, ...extra });
  render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
  await screen.findByDisplayValue("Acme");
  fireEvent.click(screen.getByRole("tab", { name: /collections/i }));
};
const save = () => fireEvent.click(screen.getAllByRole("button", { name: /save changes/i })[0]);

describe.each([
  ["KWD", "0.001", "1.2345", "1.250"],
  ["JPY", "1", "10.5", "10"],
  ["GBP", "0.01", "1.005", "1.25"],
])("collections amounts in %s", (currency, step, tooFine, fine) => {
  it(`fixed late fee has step ${step} and minimum 0`, async () => {
    await open(currency);
    const input = await screen.findByLabelText("Late payment fee flat amount");
    expect(input).toHaveAttribute("step", step);
    expect(input).toHaveAttribute("min", "0");
  });

  it("flat penalty value follows the currency; a percentage penalty keeps 0.01", async () => {
    await open(currency, { penalty_settings: { type: "flat", value: 0 } });
    const penalty = await screen.findByLabelText("Penalty value");
    expect(penalty).toHaveAttribute("step", step);
    fireEvent.change(screen.getByLabelText("Penalty type"), { target: { value: "percentage" } });
    expect(screen.getByLabelText("Penalty value")).toHaveAttribute("step", "0.01");
  });

  it("refuses a fixed late fee with too many decimals (no API call) and saves a valid one", async () => {
    await open(currency);
    const input = await screen.findByLabelText("Late payment fee flat amount");
    fireEvent.change(input, { target: { value: tooFine } });
    save();
    expect(await screen.findByRole("alert")).toHaveTextContent(new RegExp(`Late fee \\(fixed\\) (must be a whole number|can have at most \\d decimal place).* for ${currency}`));
    expect(m.updateConfig).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: fine } });
    save();
    await waitFor(() => expect(m.updateConfig).toHaveBeenCalledTimes(1));
    expect(Number(m.updateConfig.mock.calls[0][0].late_payment_fee_flat)).toBe(Number(fine));
  });

  it("refuses a flat penalty with too many decimals, but a percentage penalty is not checked", async () => {
    await open(currency, { penalty_settings: { type: "flat", value: 0 } });
    const penalty = await screen.findByLabelText("Penalty value");
    fireEvent.change(penalty, { target: { value: tooFine } });
    save();
    expect(await screen.findByRole("alert")).toHaveTextContent(/Penalty value/);
    expect(m.updateConfig).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Penalty type"), { target: { value: "percentage" } });
    save();
    await waitFor(() => expect(m.updateConfig).toHaveBeenCalledTimes(1));
  });
});
