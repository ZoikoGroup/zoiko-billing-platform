import { useState } from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const svc = vi.hoisted(() => ({ companies: [] }));
vi.mock("../../tax-governance/governanceService", async (original) => ({ ...(await original()),
  listLegalEntities: vi.fn(async () => ({ items: svc.companies, total: svc.companies.length })) }));
import CustomerFormDialog from "./customer-form-dialog";

const UK = { id: 1, legal_name: "Zoiko Mobile UK Ltd", country_code: "GB", is_default: true, is_active: true };
const AU = { id: 2, legal_name: "Zoiko AU Pty Ltd", country_code: "AU", is_default: false, is_active: true };
const EMPTY = { company_name: "", display_name: "", email: "", phone: "", website: "", customer_type: null, currency: "GBP", payment_terms: "net_30",
  credit_limit: "", credit_days: 30, billing_address: "", shipping_address: "", billing_country: "", shipping_country: "", shipping_same_as_billing: false, notes: "" };
let now;
const confirm = vi.fn();
const onCancel = vi.fn();
function Harness({ initial = EMPTY, mode = "create" }) {
  const [values, setValues] = useState(initial);
  now = values;
  return <CustomerFormDialog mode={mode} values={values} setValues={setValues} onSubmit={() => {}} onCancel={onCancel} confirm={confirm} loading={false}
    singular="Customer" plural="Customers" defaultCustomerType="business" paymentTermsCreditDays={{ net_30: 30 }} />;
}
const billing = () => screen.getByLabelText(/^Billing Country/);
const shipping = () => screen.getByLabelText(/^Shipping Country/);
const pick = async (box, name) => { await userEvent.click(box); await userEvent.clear(box); await userEvent.type(box, name); };
beforeEach(() => { svc.companies = [UK]; confirm.mockReset(); onCancel.mockReset();
  vi.spyOn(window.navigator, "language", "get").mockReturnValue("en-IN"); vi.spyOn(window.navigator, "languages", "get").mockReturnValue(["en-IN", "hi"]); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("392: a UK organisation starts in the United Kingdom on a browser set to India, and that is not an unsaved change", async () => {
  render(<Harness />);
  await waitFor(() => expect(billing()).toHaveValue("United Kingdom"));
  expect(shipping()).toHaveValue("United Kingdom");
  expect(screen.queryByTestId("outside-note")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(confirm).not.toHaveBeenCalled();
  expect(onCancel).toHaveBeenCalled();
});

it("392: with companies in two countries it starts with the main one, whatever their order", async () => {
  svc.companies = [AU, UK];
  render(<Harness />);
  await waitFor(() => expect(billing()).toHaveValue("United Kingdom"));
  await pick(billing(), "Australia");
  expect(now.billing_country).toBe("Australia");
  expect(screen.queryByTestId("outside-note")).toBeNull();
  await pick(billing(), "India");
  expect(screen.getByTestId("outside-note")).toHaveTextContent("This customer is outside Australia and United Kingdom.");
});

it("392: a country that is already there (a link, an existing customer) stays", async () => {
  const { unmount } = render(<Harness initial={{ ...EMPTY, billing_country: "Australia" }} />);
  await waitFor(() => expect(shipping()).toHaveValue("Australia"));
  expect(billing()).toHaveValue("Australia");
  unmount();
  render(<Harness mode="edit" />);
  await new Promise((r) => { setTimeout(r, 20); });
  expect(now.billing_country).toBe("");
});

it("392: the shipping country follows the billing one until the person chooses it, and is never empty", async () => {
  render(<Harness />);
  await waitFor(() => expect(billing()).toHaveValue("United Kingdom"));
  await pick(billing(), "Australia");
  expect(shipping()).toHaveValue("Australia");
  await userEvent.click(screen.getByLabelText("Same as billing"));
  expect(now.shipping_country).toBe("Australia");
  await pick(billing(), "India");
  expect(now.shipping_country).toBe("India");
  await userEvent.click(screen.getByLabelText("Same as billing"));
  expect(shipping()).toHaveValue("India");
  await pick(shipping(), "Australia");
  await pick(billing(), "United Kingdom");
  expect(shipping()).toHaveValue("Australia");
  await userEvent.clear(shipping());
  fireEvent.blur(shipping());
  expect(now.shipping_country).toBe("United Kingdom");
});

it("392: an address outside every company's country gets a note, and saving stays possible", async () => {
  render(<Harness initial={{ ...EMPTY, company_name: "Acme", email: "a@example.com" }} />);
  await waitFor(() => expect(billing()).toHaveValue("United Kingdom"));
  await pick(billing(), "India");
  expect(screen.getByTestId("outside-note")).toHaveTextContent("This customer is outside United Kingdom. Tax may not be worked out automatically.");
  expect(screen.queryByTestId("country-cleared")).toBeNull();                      // typed by the person, nothing taken out
  expect(screen.getByRole("button", { name: "Create Customer" })).toBeEnabled();
});

it("392: autofill never changes the country silently: a note with Undo", async () => {
  render(<Harness />);
  await waitFor(() => expect(billing()).toHaveValue("United Kingdom"));
  fireEvent.change(billing(), { target: { value: "India" } });                     // like autofill: a value, and no typing
  expect(screen.getByTestId("country-cleared")).toHaveTextContent("The country is now India. It was United Kingdom.");
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(billing()).toHaveValue("United Kingdom");
  expect(shipping()).toHaveValue("United Kingdom");
  await userEvent.type(screen.getByLabelText("Billing postcode"), "SW1A 1AA");
  fireEvent.change(billing(), { target: { value: "India" } });
  expect(screen.getByTestId("country-cleared")).toHaveTextContent("Taken out because the country is now India: Postcode (SW1A 1AA).");
});
