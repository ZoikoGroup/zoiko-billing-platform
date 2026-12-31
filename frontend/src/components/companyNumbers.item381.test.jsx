// Item 381: a wrong VAT number, ABN, GSTIN or company number is said while typing and Save waits; a test number only in a test organisation.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const m = vi.hoisted(() => ({ testOrg: false, details: vi.fn(), update: vi.fn() }));
vi.mock("../hooks/useCapabilities", () => ({
  default: () => ({ can: () => true, role: "org_admin", ready: true, capabilities: {}, usesLegacyTax: true, testOrganization: m.testOrg }),
}));
vi.mock("../service/orgAdminService", () => ({ getOrganizationDetails: (...a) => m.details(...a), updateOrganizationDetails: (...a) => m.update(...a) }));
vi.mock("../service/billingService", () => ({
  stripeConnectApi: { getStatus: () => Promise.resolve({ connected: false, status: "pending_onboarding", connect_configured: false }),
                      getOnboardingUrl: vi.fn(), sync: vi.fn(), disconnect: vi.fn(), completeOAuth: vi.fn() },
}));
// The organization page also shows this card. Its own request could answer after the test page was closed ("window is not defined" in CI).
vi.mock("./notifications/EmailDeliveryStatusCard", () => ({ default: () => null }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user: { role: "org_admin" } }) }));

import CustomerFormDialog from "../modules/billing/customers/customer-form-dialog";
import OrgAdminOrganizationPage from "../modules/organization-admin/OrganizationPage";

const NOTE = "Test number, only for test organisations";
const CUSTOMER = { id: 7, company_name: "Harbour Books", email: "a@example.com", billing_country: "United Kingdom", vat_number: "", tax_id: "" };

function Dialog({ initial = CUSTOMER }) {
  const [values, setValues] = useState(initial);
  return <CustomerFormDialog mode="edit" values={values} setValues={setValues} onSubmit={vi.fn()} onCancel={vi.fn()} confirm={vi.fn()} loading={false}
    error={null} limitError={null} onDismissLimit={() => {}} singular="Customer" plural="Customers" defaultCustomerType="business"
    requireBillingAddress={false} requireTaxId={false} paymentTermsCreditDays={{ net_30: 30 }} />;
}
const type = (id, value) => fireEvent.change(document.getElementById(id), { target: { value } });

beforeEach(() => {
  m.testOrg = false;
  m.update.mockResolvedValue({});
  m.details.mockResolvedValue({ name: "Harbour Books", code: "HB", status: "active", country: "United Kingdom", currency: "GBP",
                                timezone: "Europe/London", registration_number: "123", tax_no: "" });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("item 381: a customer's VAT number", () => {
  const save = () => screen.getByRole("button", { name: /save|update/i });

  it("says what is wrong while typing and blocks Save until it is right, with or without spaces", () => {
    render(<Dialog />);
    type("customer-edit-vat_number", "GB98078068");
    expect(screen.getByText(/A UK VAT number is GB followed by 9 digits .*This one has 8\./)).toBeTruthy();
    expect(save().disabled).toBe(true);
    type("customer-edit-vat_number", "GB 980 7806 84");
    expect(screen.queryByText(/A UK VAT number is/)).toBeNull();
    expect(save().disabled).toBe(false);
  });

  it("refuses a test number in a real organisation and marks it in a test one", () => {
    const { unmount } = render(<Dialog />);
    type("customer-edit-vat_number", "GB123456789");
    expect(screen.getByText(/This is a test number\./)).toBeTruthy();
    expect(save().disabled).toBe(true);
    unmount();
    m.testOrg = true;
    render(<Dialog />);
    type("customer-edit-vat_number", "GB123456789");
    expect(screen.getByText(NOTE)).toBeTruthy();
    expect(save().disabled).toBe(false);
  });

  it("never blocks a customer because of a number saved earlier", () => {
    render(<Dialog initial={{ ...CUSTOMER, vat_number: "GB111111111" }} />);
    type("customer-edit-email", "b@example.com");
    expect(save().disabled).toBe(false);
  });
});

describe("item 381: My Organization", () => {
  const open = async () => {
    render(<MemoryRouter><OrgAdminOrganizationPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: /edit organization/i }));
  };
  const save = () => screen.getByRole("button", { name: /save/i });

  it("checks the tax ID and the company number, but not the one already saved", async () => {
    await open();
    type("org-edit-city", "Leeds");
    expect(save().disabled).toBe(false);                    // "123" was saved before this rule
    type("org-edit-registration_number", "1656498");
    expect(screen.getByText(/A UK company number has 8 characters.*This one has 7\./)).toBeTruthy();
    expect(save().disabled).toBe(true);
    type("org-edit-registration_number", "16564980");
    type("org-edit-tax_no", "GB980780685");
    expect(screen.getByText(/check digits don't match/)).toBeTruthy();
    expect(save().disabled).toBe(true);
    type("org-edit-tax_no", "GB980780684");
    expect(save().disabled).toBe(false);
  });
});
