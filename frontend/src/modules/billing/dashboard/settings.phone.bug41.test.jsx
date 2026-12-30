import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// BUG-41: Billing Phone took letters, and the reason a number was refused
// never reached the field.
const m = vi.hoisted(() => ({ updateConfig: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: {
    getConfig: () => Promise.resolve({ company_name: "Acme", country: "India" }), updateConfig: (...a) => m.updateConfig(...a),
    get: () => Promise.resolve({}), update: () => Promise.resolve({}),
    getExchangeRates: () => Promise.resolve(null), refreshExchangeRates: () => Promise.resolve(null),
    validateConfig: () => Promise.resolve({}), getHealth: () => Promise.resolve({}),
    listEmailTemplates: () => Promise.resolve([]), getNumberingDiagnostics: () => Promise.resolve([]),
    getTaxDiagnostics: () => Promise.resolve([]), getExchangeRateDiagnostics: () => Promise.resolve({}),
    testSmtp: () => Promise.resolve({}), previewEmailTemplate: () => Promise.resolve({}), validateFull: () => Promise.resolve({}),
  },
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));
if (typeof HTMLElement !== "undefined") {
  HTMLElement.prototype.scrollIntoView = function noop() {};
  HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};
}
import BillingSettingsPage from "./settings";

beforeEach(() => { vi.clearAllMocks(); m.updateConfig.mockResolvedValue({}); });
afterEach(() => cleanup());

const type = async (value) => {
  render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
  const field = await screen.findByLabelText("Billing Phone", { selector: "input" });
  fireEvent.change(field, { target: { value } });
  return field;
};
const save = () => fireEvent.click(screen.getAllByRole("button", { name: /^save/i })[0]);

describe("BUG-41 Billing Phone", () => {
  it("letters never appear in the field", async () => {
    expect(await type("9876543210xsssssss")).toHaveValue("9876543210");
  });

  it("a wrong number is explained on leaving the field and is not saved", async () => {
    const field = await type("11111111111");
    fireEvent.blur(field);
    expect(screen.getByText(/^India phone numbers must have 10 digits/)).toBeInTheDocument();
    save();
    expect(m.updateConfig).not.toHaveBeenCalled();
  });

  it("a valid number is saved", async () => {
    await type("+91 98765 43210");
    save();
    await waitFor(() => expect(m.updateConfig).toHaveBeenCalledTimes(1));
    expect(m.updateConfig.mock.calls[0][0].billing_phone).toBe("+91 98765 43210");
  });

  it("a server refusal is shown on its own field", async () => {
    m.updateConfig.mockRejectedValue(new Error("Validation failed: billing_phone: Not a real number, e.g. this one; website: Bad address"));
    await type("+91 98765 43210");
    save();
    expect(await screen.findByText("Not a real number, e.g. this one")).toBeInTheDocument();
    expect(screen.getByText("Bad address")).toBeInTheDocument();
  });
});

it("item 333: an empty billing email says Not set and its example can't be read as a saved address", async () => {
  render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
  const field = await screen.findByLabelText("Billing Email", { selector: "input" });
  expect(field).toHaveValue("");
  expect(field.placeholder).toBe("e.g. billing@example.com");
  expect(screen.getByTestId("billing_email-not-set")).toHaveTextContent("Not set");
  fireEvent.change(field, { target: { value: "accounts@example.com" } });
  expect(screen.queryByTestId("billing_email-not-set")).toBeNull();
});
