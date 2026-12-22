import { describe, it, expect, vi, beforeEach, afterAll } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

vi.mock("../../service/approvalsService", () => ({
  listApprovals: vi.fn(), approveItem: vi.fn(), rejectItem: vi.fn(),
}));
const who = { role: "finance_approver" };
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ role: who.role }) }));
vi.mock("../../api/client", () => ({ getStoredUser: () => ({ role: who.role }) }));

import ApprovalsPage, { introFor } from "./ApprovalsPage";
import { listApprovals, approveItem, rejectItem } from "../../service/approvalsService";

const item = (over = {}) => ({
  key: "credit_note:1", type: "credit_note", id: "1", tab: "credit", title: "Credit note CN-1", summary: "Goodwill",
  created_by: "maker@x.com", created_at: "2026-12-01T10:00:00Z", amount: "50.00", currency: "USD",
  link: "/billing/credit-notes/1", diff: [], consequence: "This issues the credit note and posts the credit.",
  can_decide: true, ...over,
});
const renderPage = () => render(<MemoryRouter><ApprovalsPage /></MemoryRouter>);

beforeEach(() => { vi.clearAllMocks(); });

describe("ApprovalsPage", () => {
  it("shows the empty state when nothing waits", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {} });
    renderPage();
    expect(await screen.findByText(/nothing|no approvals|all caught up/i)).toBeInTheDocument();
  });

  it("shows an error when loading fails", async () => {
    listApprovals.mockRejectedValue(new Error("boom"));
    renderPage();
    expect(await screen.findByText(/boom/)).toBeInTheDocument();
  });

  it("filters by tab", async () => {
    listApprovals.mockResolvedValue({ items: [item(), item({ key: "refund:2", type: "refund", id: "2", tab: "credit", title: "Refund R-2" }),
      item({ key: "debit_note:3", type: "debit_note", id: "3", tab: "debit", title: "Debit D-3" })], counts: {} });
    renderPage();
    expect(await screen.findByText("Debit D-3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: /Debit notes/ }));
    expect(screen.queryByText("Credit note CN-1")).not.toBeInTheDocument();
    expect(screen.getByText("Debit D-3")).toBeInTheDocument();
  });

  it("asks for confirmation before approving", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    approveItem.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Approve Credit note CN-1" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/issues the credit note/)).toBeInTheDocument();
    expect(approveItem).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(approveItem).toHaveBeenCalledWith("credit_note", "1", { version: undefined }));
  });

  it("will not reject without a reason", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    rejectItem.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Reject Credit note CN-1" }));
    const dialog = screen.getByRole("dialog");
    const go = within(dialog).getByRole("button", { name: "Reject" });
    expect(go).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText(/Reason/), "Wrong amount");
    expect(go).toBeEnabled();
    await userEvent.click(go);
    await waitFor(() => expect(rejectItem).toHaveBeenCalledWith("credit_note", "1", "Wrong amount", undefined));
  });

  it("disables the buttons on your own request and says why", async () => {
    listApprovals.mockResolvedValue({ items: [item({ can_decide: false, cannot_decide_reason: "You requested this yourself." })], counts: {} });
    renderPage();
    expect(await screen.findByRole("button", { name: "Approve Credit note CN-1" })).toBeDisabled();
    expect(screen.getByText("You requested this yourself.")).toBeInTheDocument();
  });

  it("shows the server's message when a decision fails", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {} });
    approveItem.mockRejectedValue(new Error("Cannot approve your own entry"));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Approve Credit note CN-1" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot approve your own entry");
  });
});

describe("Other tax approvals link", () => {
  it("links to Tax governance with the pending count", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {}, other_tax_approvals: { count: 2, label: "Other tax approvals", destination: "Tax governance", link: "/billing/tax/governance/overview" } });
    renderPage();
    const link = await screen.findByRole("link", { name: /Other tax approvals → Tax governance \(2\)/ });
    expect(link).toHaveAttribute("href", "/billing/tax/governance/overview");
  });
});

describe("Changed or already decided", () => {
  afterEach(() => { who.role = "finance_approver"; });
  it("sends the version it showed and reloads the list on a conflict", async () => {
    listApprovals.mockResolvedValue({ items: [item({ version: "v1" })], counts: {} });
    approveItem.mockRejectedValue(Object.assign(new Error("This request changed after you opened it."), { status: 409 }));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Approve Credit note CN-1" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("changed after you opened it");
    expect(approveItem).toHaveBeenCalledWith("credit_note", "1", { version: "v1" });
    await waitFor(() => expect(listApprovals).toHaveBeenCalledTimes(2));
  });

  it("asks the only admin to confirm approving their own entry, then sends the confirmation", async () => {
    who.role = "org_admin";
    listApprovals.mockResolvedValue({
      items: [item({ needs_confirmation: true, confirmation_question: "You are the only admin. Approve your own entry?" })],
      counts: {},
      approver_situation: { mode: "sole_admin", has_finance_approver: false, link: "/organization-admin/users", message: "You're the only admin: you approve your own credit notes." },
    });
    approveItem.mockResolvedValue({});
    renderPage();
    expect(await screen.findByTestId("fallback-banner")).toHaveTextContent(/only admin: you approve your own/);
    await userEvent.click(await screen.findByRole("button", { name: "Approve Credit note CN-1" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByTestId("self-approval-question")).toHaveTextContent("You are the only admin. Approve your own entry?");
    expect(approveItem).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, approve my own entry" }));
    await waitFor(() => expect(approveItem).toHaveBeenCalledWith("credit_note", "1", { version: undefined, confirm_self_approval: true }));
  });

  it("shows no banner and no confirmation when the organization has a Finance Approver", async () => {
    listApprovals.mockResolvedValue({ items: [item()], counts: {}, fallback_banner: null });
    renderPage();
    await screen.findByText("Credit note CN-1");
    expect(screen.queryByTestId("fallback-banner")).not.toBeInTheDocument();
  });
});

describe("ApprovalsPage intro and banner by situation", () => {
  const BANNER = "Your organization has no Finance Approver";
  const situation = (mode) => ({ mode, has_finance_approver: mode === "finance_approver", link: "/organization-admin/users", banner: `${BANNER}, so an Org Admin decides these.` });
  beforeEach(() => { who.role = "org_admin"; });
  afterAll(() => { who.role = "finance_approver"; });

  it("the three intro texts", () => {
    expect(introFor("finance_approver")).toBe("A Finance Approver decides these.");
    expect(introFor("org_admins")).toBe("Requests waiting for a decision.");   // the situation is explained once, in the banner
    expect(introFor("sole_admin")).toBe("Requests waiting for a decision.");
  });

  it("organization has a Finance Approver: that text, and no banner", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {}, approver_situation: situation("finance_approver") });
    renderPage();
    expect(await screen.findByText("A Finance Approver decides these.")).toBeInTheDocument();
    expect(screen.queryByTestId("fallback-banner")).toBeNull();
  });

  it("no Finance Approver and 2+ Org Admins: another Org Admin decides, and the add-Finance-Approver banner shows even with nothing waiting", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {}, approver_situation: { ...situation("org_admins"), message: "You have no Finance Approver: another Org Admin (never the requester) approves your credit notes." } });
    renderPage();
    const banner = await screen.findByTestId("fallback-banner");
    expect(banner).toHaveTextContent(/another Org Admin \(never the requester\) approves/);
    expect(screen.getAllByTestId("fallback-banner")).toHaveLength(1);                      // never a duplicate
    expect(within(banner).getByRole("link", { name: "Add a Finance Approver" })).toHaveAttribute("href", "/organization-admin/users");
  });

  it("sole Org Admin: may approve their own after confirming, and the banner shows", async () => {
    listApprovals.mockResolvedValue({ items: [], counts: {}, approver_situation: { ...situation("sole_admin"), message: "You're the only admin: you approve your own credit notes after confirming." } });
    renderPage();
    expect(await screen.findByText(/You're the only admin: you approve your own credit notes after confirming/)).toBeInTheDocument();
    expect(screen.getAllByTestId("fallback-banner")).toHaveLength(1);
  });

  it("the Finance Approver's own intro is unchanged and has no banner", async () => {
    who.role = "finance_approver";
    listApprovals.mockResolvedValue({ items: [], counts: {}, approver_situation: situation("org_admins") });
    renderPage();
    expect(await screen.findByText(/Everything waiting for your decision/)).toBeInTheDocument();
    expect(screen.queryByTestId("fallback-banner")).toBeNull();
  });
});
