import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({ suggestTaxCodes: vi.fn(), sendTaxCodes: vi.fn() }));
vi.mock("../../tax-governance/smartHelpService", () => m);
import TaxCodeDialog from "./tax-code-dialog";

const codes = [{ tax_code_id: 7, code: "DIG-STD", name: "Digital services" }, { tax_code_id: 8, code: "PRO-STD", name: "Professional services" }];
beforeEach(() => {
  m.suggestTaxCodes.mockResolvedValue({ codes, items: [
    { product_id: 1, name: "Cloud plan", company: "AU Pty Ltd", state: "suggested", suggested_code: { ...codes[0], why: "its type" }, note: "Suggested because of its type." },
    { product_id: 2, name: "Mobile SIM", state: "own_treatment", note: 'Needs its own tax treatment: "Mobile" looks like a telecom product.' },
    { product_id: 3, name: "Advice", state: "none", note: "No single code fits." }, { product_id: 4, name: "Old", state: "approved", current_code: "DIG-STD" }] });
  m.sendTaxCodes.mockResolvedValue({ sent: 2, items: [{ product_id: 1, result: "created" }, { product_id: 3, result: "created" }] });
});

it("247: suggestions are shown for review, telecom products can't be given one here, and the accepted rows go as one request", async () => {
  const onClose = vi.fn();
  render(<TaxCodeDialog productIds={[1, 2, 3, 4]} onClose={onClose} />);
  expect(await screen.findByLabelText("Tax code for Cloud plan")).toHaveValue("7");
  expect(within(screen.getByTestId("tax-code-2")).getByText("Needs its own tax treatment")).toBeInTheDocument();
  expect(screen.queryByLabelText("Tax code for Mobile SIM")).toBeNull();
  expect(screen.queryByLabelText("Tax code for Old")).toBeNull();
  expect(m.sendTaxCodes).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Tax code for Advice"), { target: { value: "8" } });
  fireEvent.click(screen.getByRole("button", { name: "Send 2 for approval" }));
  await waitFor(() => expect(m.sendTaxCodes).toHaveBeenCalledWith([{ product_id: 1, tax_code_id: 7 }, { product_id: 3, tax_code_id: 8 }]));
  expect(await screen.findByText("2 products were sent to the Finance Approver.")).toBeInTheDocument();
});
