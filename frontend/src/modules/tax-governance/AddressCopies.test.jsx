import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({ get: vi.fn(), copy: vi.fn() }));
vi.mock("./governanceService", () => ({ getAddressCopies: (...a) => m.get(...a), copyCompanyAddress: (...a) => m.copy(...a) }));

import AddressCopies from "./AddressCopies";

const org = { place: "organization", label: "My Organization", address: "7 Old Wharf, Bristol", used: "Zoiko's invoices to you use it.", can_copy: true };
const settings = { place: "billing_settings", label: "Billing Settings", address: null, used: "A receipt prints this one.", can_copy: true };
const data = { entity_id: 3, company: "Test Ltd", address: "1 New Street, Leeds", places: [org, settings] };
beforeEach(() => { m.get.mockReset().mockResolvedValue(data); m.copy.mockReset(); });

it("346: warns, and one click updates one place with the two addresses that were shown", async () => {
  m.copy.mockResolvedValue({ ...data, places: [settings] });
  const onDone = vi.fn();
  render(<AddressCopies admin entityId={3} onDone={onDone} />);
  expect(await screen.findByText("Your addresses differ")).toBeInTheDocument();
  expect(screen.getByTestId("address-copy-billing_settings")).toHaveTextContent("has no address");
  expect(m.copy).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Update My Organization" }));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("My Organization now has this address."));
  expect(m.copy).toHaveBeenCalledWith({ place: "organization", shown: "1 New Street, Leeds", current: "7 Old Wharf, Bristol" });
  expect(onDone).toHaveBeenCalledWith("organization");
  expect(screen.queryByTestId("address-copy-organization")).toBeNull();
});

it("346: others see the warning without a button; another country has none either", async () => {
  m.get.mockResolvedValue({ ...data, places: [org, { ...settings, can_copy: false }] });
  const { unmount } = render(<AddressCopies admin={false} />);
  expect(await screen.findByText(/An Org Admin can update it/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
  unmount();
  render(<AddressCopies admin />);
  expect(await screen.findByText(/another country/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Update Billing Settings" })).toBeNull();
});

it("346: a refused copy says so, and equal addresses or another company show nothing", async () => {
  m.copy.mockRejectedValue(new Error("One of the addresses has changed. Reload the page and look again."));
  const { unmount } = render(<AddressCopies admin />);
  fireEvent.click(await screen.findByRole("button", { name: "Update My Organization" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Reload the page");
  unmount();
  const other = render(<AddressCopies admin entityId={9} />);
  await waitFor(() => expect(m.get).toHaveBeenCalledTimes(2));
  expect(other.container).toBeEmptyDOMElement();
});
