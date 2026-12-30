import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const m = vi.hoisted(() => ({ list: vi.fn(), preview: vi.fn(), copy: vi.fn() }));
vi.mock("../../service/commercialService", () => ({ listOrganizations: (...a) => m.list(...a), previewSetupCopy: (...a) => m.preview(...a), copySetup: (...a) => m.copy(...a) }));
import CopySetupDialog from "./CopySetupDialog";

const counts = { products: 14, product_plans: 1, subscription_plans: 0, categories: 3, settings: 2, tax_code_requests: 12 };
const PREVIEW = { source: { id: 1, name: "Group A" }, target: { id: 2, name: "Group B" }, counts, already_there: { categories: 0, products: 1, subscription_plans: 0 },
  without_tax_code: 2, typed_rates: 1, settings: ["Base currency", "Invoice footer"], held: [{ label: "Invoice notes", why: "The text names the source organization." }], mark: "m1" };
beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue({ organizations: [{ id: 1, organization_name: "Group A", organization_code: "GA" }, { id: 2, organization_name: "Group B", organization_code: "GB" }] });
  m.preview.mockResolvedValue(PREVIEW);
});
afterEach(cleanup);
const start = async (props) => {
  render(<CopySetupDialog targetId={2} onClose={() => {}} onCopied={() => {}} {...props} />);
  await screen.findAllByRole("option", { name: "Group A (GA)" });
};
const from = (v) => fireEvent.change(screen.getByLabelText(/Copy from/), { target: { value: v } });

it("shows what is copied, what stays behind and what the target still has to do; copies only with a click and a reason", async () => {
  const done = vi.fn();
  m.copy.mockResolvedValue({ counts, target: { id: 2, name: "Group B" }, held: [], without_tax_code: 2 });
  await start({ onCopied: done });
  expect(screen.getByRole("button", { name: "Copy" })).toBeDisabled();
  from("1");
  const p = await screen.findByTestId("copy-preview");
  for (const words of ["14 products", "3 categories", "1 product price plan", "12 tax code requests", "Base currency, Invoice footer", "Invoice notes: The text names the source", "1 product has a typed tax rate", "Never copied: users, customers"]) expect(p).toHaveTextContent(words);
  fireEvent.click(screen.getByRole("button", { name: "Copy" }));
  expect(await screen.findByText(/at least 10 characters\.$/, { selector: "[role=alert], [role=alert] *" })).toBeInTheDocument();
  expect(m.copy).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "New group company" } });
  fireEvent.click(screen.getByRole("button", { name: "Copy" }));
  await waitFor(() => expect(m.copy).toHaveBeenCalledWith({ source_id: 1, target_id: 2, reason: "New group company", mark: "m1" }));
  expect(done.mock.calls[0][0]).toMatch(/^Copied to Group B: 14 products, .*wait for that organization's Finance Approver/);
});

it("refuses the same organization twice, and loads a new preview when something changed", async () => {
  await start();
  from("2");
  expect(await screen.findByText("Choose two different organizations.")).toBeInTheDocument();
  expect(m.preview).not.toHaveBeenCalled();
  from("1");
  await screen.findByTestId("copy-preview");
  m.copy.mockRejectedValue(new Error("Something changed since the preview."));
  fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "New group company" } });
  fireEvent.click(screen.getByRole("button", { name: "Copy" }));
  expect(await screen.findByText("Something changed since the preview.")).toBeInTheDocument();
  await waitFor(() => expect(m.preview).toHaveBeenCalledTimes(2));
});

it("has nothing to press when the target already has all of it", async () => {
  m.preview.mockResolvedValue({ ...PREVIEW, counts: Object.fromEntries(Object.keys(counts).map((k) => [k, 0])), settings: [], held: [], typed_rates: 0, without_tax_code: 0 });
  await start();
  from("1");
  expect(await screen.findByText(/Nothing to copy: Group B already has all of it/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Copy" })).toBeDisabled();
});
