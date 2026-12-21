// UX-010: every control in the New Customer dialog has an accessible name.
import { describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { render } from "@testing-library/react";
import { axe } from "jest-axe";
import CustomerFormDialog from "./customer-form-dialog";

const EMPTY = {
  company_name: "", display_name: "", email: "", phone: "", website: "",
  customer_type: null, currency: "USD", payment_terms: "net_30", credit_limit: "", credit_days: 30,
  billing_address: "", shipping_address: "", billing_country: "IN", shipping_country: "",
  shipping_same_as_billing: false, notes: "",
};

function Harness() {
  const [values, setValues] = useState(EMPTY);
  return (
    <CustomerFormDialog mode="create" values={values} setValues={setValues} onSubmit={vi.fn()} onCancel={vi.fn()}
      loading={false} error={null} limitError={null} onDismissLimit={() => {}} singular="Customer" plural="Customers"
      defaultCustomerType="business" requireBillingAddress={false} requireTaxId={false}
      paymentTermsCreditDays={{ net_30: 30 }} onBillingCountryChange={() => {}} />
  );
}

describe("New Customer dialog accessibility", () => {
  it("every form control has a name", async () => {
    render(<Harness />);
    const unnamed = [...document.querySelectorAll("input, select, textarea")].filter((el) => {
      if (el.type === "hidden") return false;
      const id = el.id;
      const labelled = (id && document.querySelector(`label[for="${id}"]`)) || el.closest("label") || el.getAttribute("aria-label") || el.getAttribute("aria-labelledby");
      return !labelled;
    });
    expect(unnamed.map((el) => `${el.tagName}#${el.id}[${el.type}]`)).toEqual([]);
    const results = await axe(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.filter((v) => ["label", "select-name", "button-name"].includes(v.id))).toEqual([]);
  });
});
