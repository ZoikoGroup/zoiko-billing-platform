import { beforeEach, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const api = vi.hoisted(() => ({ getContractFeatures: vi.fn(), setContractFeatureNo: vi.fn(), revokeCommercialOverride: vi.fn() }));
vi.mock("../../service/commercialService", () => api);

import ContractFeatures from "./ContractFeatures";

const f = (key, extra = {}) => ({ entitlement_definition_id: key.length, key, label: key, included: true, checked: true, source: "contract", change: null, ...extra });
const REASON = "Not in the signed order form.";
const body = (...features) => ({ organization_id: 7, is_contract: true, plan_name: "Enterprise", features });
const show = () => render(<MemoryRouter><ContractFeatures organizationId="7" orgName="Acme Ltd" /></MemoryRouter>);
const line = async (name) => (await screen.findByText(name)).closest("li");
const DUNNING = "Dunning & collections";

beforeEach(() => vi.clearAllMocks());

it("lists the features in plain words and asks for a reason before setting one to No", async () => {
  api.getContractFeatures.mockResolvedValue(body(f("billing.recurring.manage"), f("collections.dunning"), f("security.sso", { label: "Single sign-on", checked: false })));
  api.setContractFeatureNo.mockResolvedValue(body(f("collections.dunning", { change: { id: 9, status: "pending_approval", included: false, reason: REASON, requested_by_me: true } })));
  show();
  expect(within(await line("Recurring billing & subscriptions")).getByRole("img", { name: "Included" })).toBeInTheDocument();
  expect(await line("Single sign-on")).toHaveTextContent("Kept on record only.");
  fireEvent.click(screen.getByRole("button", { name: `Set ${DUNNING} to No` }));
  const dialog = screen.getByRole("dialog");
  const send = within(dialog).getByRole("button", { name: "Send for approval" });
  expect(send).toBeDisabled();
  fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: REASON } });
  fireEvent.click(send);
  await waitFor(() => expect(api.setContractFeatureNo).toHaveBeenCalledWith("7", 19, REASON));
  expect(await screen.findByRole("status")).toHaveTextContent("It stays on until a different Super Admin approves it.");
  const row = await line(DUNNING);
  expect(row).toHaveTextContent("No, waiting for approval");
  expect(within(row).getByRole("link", { name: "See the request" })).toHaveAttribute("href", "/super-admin/commercial/overrides");
  expect(within(row).queryByRole("button")).toBeNull();
});

it("shows a feature that was set to No with its reason, and can undo it", async () => {
  api.getContractFeatures.mockResolvedValue(body(f("collections.dunning", { included: false, source: "change", change: { id: 9, status: "approved", included: false, reason: REASON } })));
  api.revokeCommercialOverride.mockResolvedValue({});
  show();
  const row = await line(DUNNING);
  expect(within(row).getByRole("img", { name: "Not included" })).toBeInTheDocument();
  expect(row).toHaveTextContent(`Changed by Zoiko: ${REASON}`);
  fireEvent.click(within(row).getByRole("button", { name: `Undo the change to ${DUNNING}` }));
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Added to the contract." } });
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(api.revokeCommercialOverride).toHaveBeenCalledWith(9, "Added to the contract."));
});

it("says when a company is not on a contract, and offers no button when the contract already says No", async () => {
  api.getContractFeatures.mockResolvedValueOnce({ organization_id: 7, is_contract: false, plan_name: "Business", features: [] });
  const { unmount } = show();
  expect(await screen.findByText(/Acme Ltd is not on a contract plan/)).toBeInTheDocument();
  unmount();
  api.getContractFeatures.mockResolvedValueOnce(body(f("collections.dunning", { included: false })));
  show();
  const row = await line(DUNNING);
  expect(row).toHaveTextContent("The contract says No.");
  expect(within(row).queryByRole("button")).toBeNull();
});

it("shows a failed load with a way to try again", async () => {
  api.getContractFeatures.mockRejectedValueOnce(new Error("No connection."));
  api.getContractFeatures.mockResolvedValueOnce(body(f("collections.dunning")));
  show();
  expect(await screen.findByRole("alert")).toHaveTextContent("No connection.");
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await line(DUNNING)).toBeInTheDocument();
});
