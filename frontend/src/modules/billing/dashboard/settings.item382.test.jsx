import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({ role: "org_admin", updateConfig: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: new Proxy({
    getConfig: () => Promise.resolve({ company_name: "Albion Ltd", country: "United Kingdom", city: "Leeds", vat_number: "GB123456789", tax_number: "GB123456789", support_email: "help@example.com" }),
    updateConfig: (...a) => m.updateConfig(...a),
  }, { get: (t, k) => t[k] || (() => Promise.resolve({})) }),
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));
vi.mock("../../../hooks/useCapabilities", () => ({ default: () => ({ role: m.role, can: (n) => n !== "org_settings.write" || m.role === "org_admin", testOrganization: false }) }));
HTMLElement.prototype.scrollIntoView = function noop() {};

import BillingSettingsPage from "./settings";

beforeEach(() => { m.role = "org_admin"; m.updateConfig.mockReset(); });
afterEach(cleanup);
const open = async () => { render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>); return screen.findByLabelText("Company Name", { selector: "input" }); };
const save = () => fireEvent.click(screen.getAllByRole("button", { name: /^save/i })[0]);

it("382: an Org Admin's save sends only the company details that were changed, and shows what the save brought along", async () => {
  m.updateConfig.mockResolvedValue({ company_name: "Albion Group Ltd", city: "York" });
  const box = await open();
  await waitFor(() => expect(box).toHaveValue("Albion Ltd"));
  fireEvent.change(box, { target: { value: "Albion Group Ltd" } });
  save();
  await waitFor(() => expect(m.updateConfig).toHaveBeenCalledTimes(1));
  const sent = m.updateConfig.mock.calls[0][0];
  expect(sent.company_name).toBe("Albion Group Ltd");
  for (const k of ["city", "country", "vat_number", "tax_number"]) expect(sent).not.toHaveProperty(k);
  await waitFor(() => expect(screen.getByLabelText("City", { selector: "input" })).toHaveValue("York"));
});

it("382: a Billing Admin reads the company details and can still save the other settings", async () => {
  m.role = "billing_admin";
  m.updateConfig.mockResolvedValue({});
  const box = await open();
  await waitFor(() => expect(box).toHaveValue("Albion Ltd"));
  for (const label of ["Company Name", "Website", "Billing Phone", "City", "Postal Code", "Address Line 1"]) expect(screen.getByLabelText(label, { selector: "input" })).toHaveAttribute("readonly");
  expect(screen.getByLabelText("Country", { selector: "select" })).toBeDisabled();
  expect(screen.getByText(/Only an Organization Admin can change the company's details/)).toBeInTheDocument();
  const support = screen.getByLabelText("Support Email", { selector: "input" });
  expect(support).not.toHaveAttribute("readonly");
  fireEvent.change(support, { target: { value: "care@example.com" } });
  save();
  await waitFor(() => expect(m.updateConfig).toHaveBeenCalledTimes(1));
  const sent = m.updateConfig.mock.calls[0][0];
  expect(sent.support_email).toBe("care@example.com");
  for (const k of ["company_name", "city", "country", "vat_number"]) expect(sent).not.toHaveProperty(k);
});
