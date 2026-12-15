// BUG-14: Company Name / Display Name reject emoji inline and block Save.
import { describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import CustomerFormDialog from "./customer-form-dialog";

const EMOJI_NAME = `Aster Technologies Private Limited${String.fromCodePoint(0x1f60a, 0x1f602)}`;

const BASE = {
  company_name: "", display_name: "", email: "", phone: "", website: "",
  customer_type: null, currency: "USD", payment_terms: "net_30", credit_limit: "", credit_days: 30,
  billing_address: "", shipping_address: "", billing_country: "", shipping_country: "",
  shipping_same_as_billing: false, notes: "",
};

function Harness({ mode = "create", initial = BASE, onSubmit = vi.fn() }) {
  const [values, setValues] = useState(initial);
  return (
    <CustomerFormDialog
      mode={mode}
      values={values}
      setValues={setValues}
      onSubmit={onSubmit}
      onCancel={vi.fn()}
      confirm={vi.fn()}
      loading={false}
      error={null}
      limitError={null}
      onDismissLimit={() => {}}
      singular="Customer"
      plural="Customers"
      defaultCustomerType="business"
      requireBillingAddress={false}
      requireTaxId={false}
      paymentTermsCreditDays={{ net_30: 30 }}
      onBillingCountryChange={() => {}}
    />
  );
}

describe("CustomerFormDialog emoji validation (BUG-14)", () => {
  it("shows an inline error on Company Name as the user types and blocks Create", () => {
    const onSubmit = vi.fn();
    render(<Harness onSubmit={onSubmit} />);
    const input = document.getElementById("customer-new-company_name");
    const create = screen.getByRole("button", { name: "Create Customer" });

    fireEvent.change(input, { target: { value: "Aster Technologies" } });
    expect(screen.queryByText("Company name can't contain emojis")).toBeNull();
    expect(input).not.toHaveAttribute("aria-invalid");
    expect(create).toBeEnabled();

    fireEvent.change(input, { target: { value: EMOJI_NAME } });
    expect(screen.getByText("Company name can't contain emojis")).toBeInTheDocument();
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(create).toBeDisabled();
    fireEvent.click(create);
    expect(onSubmit).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: "Aster Technologies Private Limited" } });
    expect(screen.queryByText("Company name can't contain emojis")).toBeNull();
    expect(create).toBeEnabled();
  });

  it("blocks Save Changes on edit when the Display Name has an emoji", () => {
    const onSubmit = vi.fn();
    render(<Harness mode="edit" initial={{ ...BASE, id: 3, company_name: "Aster", display_name: "Aster" }} onSubmit={onSubmit} />);
    const save = screen.getByRole("button", { name: "Save Changes" });
    expect(save).toBeEnabled();

    const display = document.getElementById("customer-edit-display_name");
    fireEvent.change(display, { target: { value: `Aster ${String.fromCodePoint(0x1f680)}` } });
    expect(screen.getByText("Display name can't contain emojis")).toBeInTheDocument();
    expect(display).toHaveAttribute("aria-invalid", "true");
    expect(save).toBeDisabled();
    fireEvent.click(save);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("flags an emoji already saved on the customer when the edit form opens", () => {
    render(<Harness mode="edit" initial={{ ...BASE, id: 4, company_name: EMOJI_NAME, display_name: "Aster" }} />);
    expect(screen.getByText("Company name can't contain emojis")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save Changes" })).toBeDisabled();
  });

  it("accepts non-English names and business punctuation", () => {
    const onSubmit = vi.fn();
    render(<Harness onSubmit={onSubmit} />);
    const names = [
      "AT&T (India) Pvt. Ltd., R&D / Ops - O'Brien",
      String.fromCodePoint(0x091f, 0x093e, 0x091f, 0x093e), // Hindi
      String.fromCodePoint(0x534e, 0x4e3a), // Chinese
      `Soci${String.fromCodePoint(0xe9)}t${String.fromCodePoint(0xe9)} G${String.fromCodePoint(0xe9)}n${String.fromCodePoint(0xe9)}rale`,
    ];
    for (const name of names) {
      fireEvent.change(document.getElementById("customer-new-company_name"), { target: { value: name } });
      fireEvent.change(document.getElementById("customer-new-display_name"), { target: { value: name } });
      expect(screen.queryByText(/can't contain emojis/)).toBeNull();
    }
    fireEvent.click(screen.getByRole("button", { name: "Create Customer" }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });
});
