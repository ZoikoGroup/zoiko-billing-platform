import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Edit Organization drop-downs: industry, country -> state / timezone /
// currency, currency, timezone and fiscal year; plus unsaved-change guards.

const m = vi.hoisted(() => ({ details: vi.fn(), update: vi.fn() }));
vi.mock("../../service/orgAdminService", () => ({
  getOrganizationDetails: (...a) => m.details(...a),
  updateOrganizationDetails: (...a) => m.update(...a),
}));
vi.mock("../../service/billingService", () => ({
  stripeConnectApi: {
    getStatus: () => Promise.resolve({ connected: false, status: "pending_onboarding", connect_configured: true }),
    getOnboardingUrl: vi.fn(), sync: vi.fn(), disconnect: vi.fn(), completeOAuth: vi.fn(),
  },
}));
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ user: { role: "org_admin" } }) }));

import OrgAdminOrganizationPage from "./OrganizationPage";
import { applyCountryChange, formatMonthDay } from "./orgFormOptions";

const ORG = {
  name: "Acme Org", code: "ACME", status: "active", industry: "Software & SaaS", country: "India", state: "Maharashtra",
  city: "Pune", currency: "INR", timezone: "Asia/Kolkata", fiscal_year_start: "04-01", fiscal_year_end: "03-31",
};

beforeEach(() => {
  vi.clearAllMocks();
  m.details.mockResolvedValue({ ...ORG });
  m.update.mockResolvedValue({});
});
afterEach(() => cleanup());

const openEdit = async () => {
  render(<MemoryRouter><OrgAdminOrganizationPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: /edit organization/i }));
  return screen.getByRole("dialog", { name: /edit organization/i });
};
const save = () => fireEvent.click(screen.getByRole("button", { name: /save changes/i }));

describe("Edit Organization drop-downs", () => {
  it("industry, country, state, currency, timezone and fiscal year are drop-downs", async () => {
    const dialog = await openEdit();
    for (const label of ["Industry", "Country", "State / Region", "Currency", "Timezone", "Fiscal Year Start", "Fiscal Year End"]) {
      expect(within(dialog).getByLabelText(label).tagName).toBe("SELECT");
    }
    expect(within(within(dialog).getByLabelText("State / Region")).getByRole("option", { name: "Karnataka" })).toBeInTheDocument();
    expect(within(dialog).getByRole("group", { name: "Suggested for India" })).toBeInTheDocument();
  });

  it("changing country clears a foreign state and moves currency and timezone with it", async () => {
    await openEdit();
    fireEvent.change(screen.getByLabelText("Country"), { target: { value: "United States" } });
    expect(screen.getByLabelText("State / Region")).toHaveValue("");
    expect(screen.getByLabelText("Currency")).toHaveValue("USD");
    expect(screen.getByLabelText("Timezone")).not.toHaveValue("Asia/Kolkata");
    expect(screen.getByRole("status")).toHaveTextContent(/Currency set to USD/);
    fireEvent.change(screen.getByLabelText("State / Region"), { target: { value: "California" } });
    save();
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][0]).toMatchObject({ country: "United States", state: "California", currency: "USD" });
  });

  it("a deliberately chosen currency is not overridden by a country change", () => {
    const { form } = applyCountryChange({ country: "India", currency: "EUR", timezone: "Asia/Kolkata", state: "" }, "United States");
    expect(form.currency).toBe("EUR");
  });

  it("fiscal year end follows the start; a custom date can be picked by month and day", async () => {
    await openEdit();
    fireEvent.change(screen.getByLabelText("Fiscal Year Start"), { target: { value: "01-01" } });
    expect(screen.getByLabelText("Fiscal Year End")).toHaveValue("12-31");
    fireEvent.change(screen.getByLabelText("Fiscal Year Start"), { target: { value: "custom" } });
    fireEvent.change(screen.getByLabelText("Fiscal Year Start month"), { target: { value: "07" } });
    fireEvent.change(screen.getByLabelText("Fiscal Year Start day"), { target: { value: "15" } });
    expect(screen.getByLabelText("Fiscal Year End")).toHaveValue("07-14");
    save();
    await waitFor(() => expect(m.update).toHaveBeenCalled());
    expect(m.update.mock.calls[0][0]).toMatchObject({ fiscal_year_start: "07-15", fiscal_year_end: "07-14" });
  });

  it("Other… industry saves the typed value", async () => {
    await openEdit();
    fireEvent.change(screen.getByLabelText("Industry"), { target: { value: "__other__" } });
    fireEvent.change(screen.getByLabelText("Specify industry"), { target: { value: "Aerospace" } });
    save();
    await waitFor(() => expect(m.update).toHaveBeenCalled());
    expect(m.update.mock.calls[0][0]).toEqual({ industry: "Aerospace" });
  });

  it("legacy values not in a list are kept and not blanked on save", async () => {
    m.details.mockResolvedValue({ ...ORG, industry: "Widgets", state: "MH" });
    await openEdit();
    expect(screen.getByLabelText("Industry")).toHaveValue("Widgets");
    expect(screen.getByLabelText("State / Region")).toHaveValue("MH");
    expect(screen.getByRole("button", { name: /save changes/i })).toBeDisabled();   // nothing changed yet
  });
});

describe("unsaved changes", () => {
  it("Escape with edits asks first; Keep editing keeps the dialog, Discard closes it", async () => {
    await openEdit();
    fireEvent.change(screen.getByLabelText("City"), { target: { value: "Mumbai" } });
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    const bar = screen.getByRole("alertdialog", { name: /discard unsaved changes/i });
    fireEvent.click(within(bar).getByRole("button", { name: "Keep editing" }));
    expect(screen.getByRole("dialog", { name: /edit organization/i })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(screen.queryByRole("dialog", { name: /edit organization/i })).toBeNull();
    expect(m.update).not.toHaveBeenCalled();
  });

  it("the overview shows readable fiscal year and timezone", async () => {
    render(<MemoryRouter><OrgAdminOrganizationPage /></MemoryRouter>);
    expect(await screen.findByText("1 April – 31 March")).toBeInTheDocument();
    expect(screen.getByText(/Asia\/Kolkata/)).toBeInTheDocument();
    expect(formatMonthDay("02-29")).toBe("29 February");
  });
});
