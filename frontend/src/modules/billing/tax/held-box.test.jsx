import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Items 270 and 273: the reason a draft is held stays on the page, with the date of the last check and the fix.
const m = vi.hoisted(() => ({ get: vi.fn(), quote: vi.fn(), confirm: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ customerApi: { get: (...a) => m.get(...a) }, governedTaxApi: { requestQuote: (...a) => m.quote(...a) } }));
vi.mock("../../tax-governance/governanceService", () => ({ confirmSetupCustomers: (...a) => m.confirm(...a) }));
vi.mock("../../tax-governance/smartHelpService", () => ({ getKnownTowns: () => Promise.resolve([]) }));

import HeldBox from "./held-box";

const MESSAGE = "Held: GST can't be worked out yet because nobody has confirmed the customer's tax address yet. Nothing was sent to the customer.";
const held = (fix) => ({ held: { message: MESSAGE, reason: "x", checked_at: "2026-12-30T09:47:00Z", fix } });
const show = (summary, props = {}) => render(<MemoryRouter><HeldBox summary={summary} invoiceId="9" canFix onChanged={m.changed} {...props} /></MemoryRouter>);
beforeEach(() => {
  vi.clearAllMocks(); m.changed = vi.fn();
  m.get.mockResolvedValue({ display_name: "Kiwi Ltd", billing_country: "Australia", billing_address: "1 taylors road, NSW 2000", custom_fields: {} });
  m.quote.mockResolvedValue({}); m.confirm.mockResolvedValue({ items: [{ customer_id: 5, result: "created" }] });
});
afterEach(cleanup);

describe("held box", () => {
  it("shows nothing for an invoice that is not held", () => { show({ held: null }); expect(screen.queryByTestId("held-box")).toBeNull(); });

  it("says why, when it was checked, and confirms the address in place, then checks the tax again", async () => {
    show(held({ kind: "address", label: "Confirm the address", customer_id: 5 }));
    const box = screen.getByTestId("held-box");
    expect(box).toHaveTextContent(MESSAGE); expect(box).toHaveTextContent(/Last checked .*2026/);
    expect(box).not.toHaveTextContent("NOT_DETERMINED");
    fireEvent.click(within(box).getByRole("button", { name: "Confirm the address" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByTestId("address-was-split")).toHaveTextContent("1 taylors road, NSW 2000");
    expect(within(dialog).getByLabelText(/Billing street address/)).toHaveValue("1 taylors road");
    fireEvent.change(within(dialog).getByLabelText("Billing town or city"), { target: { value: "Sydney" } });
    expect(m.confirm).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Confirm the address" }));
    await waitFor(() => expect(m.changed).toHaveBeenCalled());
    expect(m.confirm).toHaveBeenCalledWith([{ customer_id: 5, country_code: "AU", line1: "1 taylors road", city: "Sydney", subdivision_code: "NSW", postal_code: "2000" }]);
    expect(m.quote).toHaveBeenCalledWith("9");
  });

  it("keeps the dialog open with the server's answer when the address is refused", async () => {
    m.confirm.mockResolvedValue({ items: [{ customer_id: 5, result: "error", message: "The postcode is not in this state." }] });
    show(held({ kind: "address", label: "Confirm the address", customer_id: 5 }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm the address" }));
    const dialog = await screen.findByRole("dialog"); await within(dialog).findByLabelText(/Billing street address/);
    fireEvent.click(within(dialog).getByRole("button", { name: "Confirm the address" }));
    expect(await within(dialog).findByText("The postcode is not in this state.")).toBeInTheDocument();
    expect(m.quote).not.toHaveBeenCalled();
  });

  it("links to the place that fixes it, checks again, and offers no button to somebody who can't fix it", async () => {
    const { unmount } = show(held({ kind: "product", label: "Open the product", link: "/billing/products/3" }));
    expect(screen.getByRole("link", { name: "Open the product" })).toHaveAttribute("href", "/billing/products/3"); unmount();
    const again = show(held({ kind: "recheck", label: "Check again" }));
    fireEvent.click(screen.getByRole("button", { name: "Check again" })); await waitFor(() => expect(m.changed).toHaveBeenCalled()); again.unmount();
    show(held({ kind: "address", label: "Confirm the address", customer_id: 5 }), { canFix: false });
    expect(screen.queryByRole("button")).toBeNull(); expect(screen.getByTestId("held-box")).toHaveTextContent("Your billing team can fix this.");
  });
});
