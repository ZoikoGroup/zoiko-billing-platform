import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), config: vi.fn(), org: vi.fn() }));
vi.mock("../service/api", () => ({ api: { get: (...a) => m.get(...a), post: (...a) => m.post(...a) } }));
vi.mock("../service/billingConfigCache", async (orig) => ({ ...(await orig()), invalidateGlobalBillingConfig: m.config }));
vi.mock("../service/orgAdminService", async (orig) => ({ ...(await orig()), invalidateOrganizationDetailsCache: m.org }));

import CompanyDetails from "./CompanyDetails";

const URL = "/api/organizations/me/company-details";
const name = { key: "name", label: "Company name", empty: [], note: null, options: [
  { option: 0, text: "Albion Ltd", places: ["My Organization", "Company record"], can_choose: true }, { option: 1, text: "Albion Shop", places: ["Billing Settings"], can_choose: true }] };
const tax = { key: "tax_number", label: "Tax number", empty: [], note: "This number comes from the company's registration, so it is the only one you can choose.", options: [
  { option: 0, text: "•••6789", places: ["Company record"], can_choose: true }, { option: 1, text: "•••4321", places: ["Billing Settings"], can_choose: false }] };
const data = { version: "v1", shared_company_id: 3, tax_number_from_registration: true, fields: [name, tax] };
beforeEach(() => { Object.values(m).forEach((f) => f.mockReset()); m.get.mockResolvedValue(data); });
afterEach(cleanup);

it("382: every value is shown with its place, nothing is chosen in advance, and one save sends the choices", async () => {
  m.post.mockResolvedValue({ ...data, fields: [] });
  const onDone = vi.fn();
  render(<CompanyDetails admin onDone={onDone} />);
  const box = await screen.findByTestId("differs-name");
  expect(box).toHaveTextContent("Albion Ltd in My Organization and Company record");
  screen.getAllByRole("radio").forEach((r) => expect(r).not.toBeChecked());
  expect(screen.getByRole("button", { name: "Save my choice everywhere" })).toBeDisabled();
  expect(within(screen.getByTestId("differs-tax_number")).getAllByRole("radio")[1]).toBeDisabled();
  fireEvent.click(screen.getByRole("radio", { name: /Albion Shop/ }));
  fireEvent.click(screen.getByRole("radio", { name: /6789/ }));
  expect(m.post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Save 2 choices everywhere" }));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("now the same everywhere"));
  expect(m.post.mock.calls).toEqual([[URL, { version: "v1", choices: { name: 1, tax_number: 0 } }]]);
  expect(onDone).toHaveBeenCalledTimes(1);
  expect(m.config).toHaveBeenCalled();
  expect(m.org).toHaveBeenCalled();
});

it("382: a Billing Admin sees the differences without any choice", async () => {
  render(<CompanyDetails admin={false} />);
  expect(await screen.findByText("An Organization Admin can choose the right value.")).toBeInTheDocument();
  expect(screen.getByText("Albion Shop")).toBeInTheDocument();
  expect(screen.queryByRole("radio")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
});

it("382: details changed by someone else are loaded again and the old choice is dropped", async () => {
  m.post.mockRejectedValue(Object.assign(new Error("The company's details have changed since you opened them. Look again, then choose."), { status: 409 }));
  render(<CompanyDetails admin />);
  fireEvent.click(await screen.findByRole("radio", { name: /Albion Shop/ }));
  fireEvent.click(screen.getByRole("button", { name: "Save my choice everywhere" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Look again");
  await waitFor(() => expect(m.get).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(screen.getByRole("radio", { name: /Albion Shop/ })).not.toBeChecked());
});

it("382: a company page says whether its details are shared or its own; an equal organization shows nothing elsewhere", async () => {
  m.get.mockResolvedValue({ ...data, fields: [] });
  const shared = render(<CompanyDetails admin entityId={3} />);
  expect(await screen.findByTestId("shared-details")).toHaveTextContent("updates all three");
  shared.unmount();
  const own = render(<CompanyDetails admin entityId={9} />);
  expect(await screen.findByTestId("own-details")).toHaveTextContent("This company's own details");
  own.unmount();
  const none = render(<CompanyDetails admin />);
  await waitFor(() => expect(m.get).toHaveBeenCalledTimes(3));
  expect(none.container).toBeEmptyDOMElement();
});

it("382: nothing is shown when the details can't be read", async () => {
  m.get.mockRejectedValue(new Error("no"));
  const { container } = render(<CompanyDetails admin />);
  await waitFor(() => expect(m.get).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});
