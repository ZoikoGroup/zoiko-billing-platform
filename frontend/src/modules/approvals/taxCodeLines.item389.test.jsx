import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

// Item 389: the Finance Approver decides the tax codes of many products in one request, all of them or the ticked ones.
const help = vi.hoisted(() => vi.fn());
vi.mock("../../service/reasonHelpService", () => ({ getReasonHelp: help }));
vi.mock("../../service/approvalsService", () => ({ listApprovals: vi.fn(), listApprovalHistory: vi.fn(), approveItem: vi.fn(), rejectItem: vi.fn() }));
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ role: "finance_approver", user: { id: 99, role: "finance_approver" } }) }));
vi.mock("../../api/client", () => ({ getStoredUser: () => ({ role: "finance_approver", id: 99 }) }));
import ApprovalsPage from "./ApprovalsPage";
import { approveItem, listApprovals, rejectItem } from "../../service/approvalsService";

const TITLE = "Tax codes for 25 products: Mobile Ltd", WHY = "Checked against the price list";
const lines = Array.from({ length: 25 }, (_, i) => ({ id: 100 + i, product: `Plan ${i + 1}`, sku: `P${i + 1}`, old: i ? null : "DIG-STD: Digital services", new: "SVC-STD: Services", warning: null }));
const batch = (over = {}) => ({
  key: "product_tax_codes:9", type: "product_tax_codes", id: 9, tab: "tax", title: TITLE, summary: "25 × SVC-STD", version: "v1", created_by: "maker@example.com", created_by_id: 5,
  created_at: "2026-12-31T09:00:00Z", link: "/billing/tax/governance/classification", next_link: "/billing/tax/governance/country-setup?country=GB&entity=7&step=6", reason_min: 10,
  diff: lines.map((l) => ({ field: l.product, old: l.old, new: l.new })), lines, consequence: "One decision for all of them.", can_decide: true, ...over,
});
const start = async (over) => {
  listApprovals.mockResolvedValue({ items: [batch(over)], counts: {} });
  render(<MemoryRouter initialEntries={["/billing/approvals"]}><ApprovalsPage /></MemoryRouter>);
  return screen.findByTestId("approval-product_tax_codes:9");
};
const openLines = async (card) => { await userEvent.click(within(card).getByRole("button", { name: `Choose products: ${TITLE}` })); return within(screen.getByTestId("review-drawer")); };
const decide = async (word) => {
  const dialog = within(screen.getByRole("dialog", { name: new RegExp(`^${word}:`) }));
  await userEvent.type(dialog.getByRole("textbox"), WHY);
  await userEvent.click(dialog.getByRole("button", { name: word }));
  return dialog;
};

beforeEach(() => { vi.clearAllMocks(); help.mockResolvedValue({}); });

describe("tax codes for many products (item 389)", () => {
  it("is one card that says what, who and how many", async () => {
    const card = await start();
    expect(card).toHaveTextContent("25 × SVC-STD");
    expect(card).toHaveTextContent("Asked by maker@example.com");
    expect(card).not.toHaveTextContent("Plan 1");
  });

  it("approves only the ticked products, with one reason, and says how many still wait", async () => {
    approveItem.mockResolvedValue({ decided: 2, failed: [], waiting: 23 });
    const drawer = await openLines(await start());
    const approve = drawer.getByRole("button", { name: "Approve selected" });
    expect(approve).toBeDisabled();
    expect(drawer.getByRole("row", { name: /Plan 1 .*P1.*DIG-STD: Digital services.*SVC-STD: Services/ })).toBeInTheDocument();
    await userEvent.click(drawer.getByRole("checkbox", { name: "Select Plan 1" }));
    await userEvent.click(drawer.getByRole("checkbox", { name: "Select Plan 3" }));
    expect(drawer.getByText("2 of 25 selected")).toBeInTheDocument();
    await userEvent.click(approve);
    expect(screen.getByText("Approve: Tax codes for 2 of 25 products")).toBeInTheDocument();
    expect(screen.getByText(/The other 23 keep waiting/)).toBeInTheDocument();
    await waitFor(() => expect(help).toHaveBeenCalledWith(expect.objectContaining({ ids: [9], lines: [100, 102] })));
    await decide("Approve");
    expect(approveItem).toHaveBeenCalledWith("product_tax_codes", 9, { version: "v1", reason: WHY, lines: [100, 102] });
    expect(await screen.findByText(/2 approved\. 23 products still wait\./)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /step 6/ })).toBeNull();
  });

  it("Select all and Shift+click", async () => {
    const user = userEvent.setup();
    const drawer = await openLines(await start());
    await user.click(drawer.getByRole("checkbox", { name: "Select all products" }));
    expect(drawer.getByText("25 of 25 selected")).toBeInTheDocument();
    await user.click(drawer.getByRole("checkbox", { name: "Select all products" }));
    await user.click(drawer.getByRole("checkbox", { name: "Select Plan 2" }));
    await user.keyboard("{Shift>}"); await user.click(drawer.getByRole("checkbox", { name: "Select Plan 11" })); await user.keyboard("{/Shift}");
    expect(drawer.getByText("10 of 25 selected")).toBeInTheDocument();
  });

  it("rejects the ticked products and names one that failed", async () => {
    rejectItem.mockResolvedValue({ decided: 1, failed: [{ line: 101, product: "Plan 2", message: "This product is no longer waiting in this request." }], waiting: 24 });
    const drawer = await openLines(await start());
    await userEvent.click(drawer.getByRole("checkbox", { name: "Select Plan 1" }));
    await userEvent.click(drawer.getByRole("checkbox", { name: "Select Plan 2" }));
    await userEvent.click(drawer.getByRole("button", { name: "Reject selected" }));
    await decide("Reject");
    expect(rejectItem).toHaveBeenCalledWith("product_tax_codes", 9, WHY, "v1", [100, 101]);
    expect(await screen.findByText(/Not rejected: Plan 2\. This product is no longer waiting/)).toBeInTheDocument();
  });

  it("still approves the whole request from the card, then links to step 6", async () => {
    approveItem.mockResolvedValue({ decided: 25, failed: [], waiting: 0 });
    const card = await start();
    await userEvent.click(within(card).getByRole("button", { name: `Approve ${TITLE}` }));
    await decide("Approve");
    expect(approveItem).toHaveBeenCalledWith("product_tax_codes", 9, { version: "v1", reason: WHY });
    expect(await screen.findByText(/25 approved\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to step 6: customer addresses" })).toHaveAttribute("href", batch().next_link);
  });
});
