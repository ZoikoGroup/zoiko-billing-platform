import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const m = vi.hoisted(() => ({ status: vi.fn() }));
vi.mock("../../service/userManagementService", () => ({
  listUsers: vi.fn(() => Promise.resolve({ users: [], total: 0 })),
  getUserSummary: vi.fn(() => Promise.resolve({ total: 0, active: 0, pending: 0, suspended: 0, invited: 0 })),
  getApproverStatus: (...a) => m.status(...a),
  inviteUser: vi.fn(), updateUser: vi.fn(), deactivateUser: vi.fn(), resendInvite: vi.fn(),
}));
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 1, role: "org_admin" } }) }));

import UserManagementPage from "./UserManagementPage";

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

describe("Finance Approver guidance on the users page", () => {
  it("warns when there is no active Finance Approver", async () => {
    m.status.mockResolvedValue({ warn_no_finance_approver: true, approval_situation: "sole_admin", message: "You're the only admin: you approve your own credit notes, refunds, write-offs, debit notes and tax adjustments after confirming. Tax activations are approved by Zoiko." });
    render(<MemoryRouter><UserManagementPage /></MemoryRouter>);
    expect(await screen.findByTestId("no-finance-approver-warning")).toHaveTextContent("You're the only admin: you approve your own credit notes");
    expect(screen.getByTestId("no-finance-approver-warning")).not.toHaveTextContent("Approvals will go to Zoiko");
  });

  it("2+ admins and no Finance Approver: says another Org Admin approves (never the requester)", async () => {
    m.status.mockResolvedValue({ warn_no_finance_approver: false, approval_situation: "org_admins", message: "You have no Finance Approver: another Org Admin (never the requester) approves your credit notes." });
    render(<MemoryRouter><UserManagementPage /></MemoryRouter>);
    expect(await screen.findByTestId("no-finance-approver-warning")).toHaveTextContent("another Org Admin (never the requester) approves");
  });

  it("shows no warning once there is one", async () => {
    m.status.mockResolvedValue({ warn_no_finance_approver: false, approval_situation: "finance_approver", message: null });
    render(<MemoryRouter><UserManagementPage /></MemoryRouter>);
    await screen.findAllByRole("button", { name: /Invite User/ });
    expect(screen.queryByTestId("no-finance-approver-warning")).toBeNull();
  });

  it("describes each role in the invite dialog", async () => {
    m.status.mockResolvedValue({ warn_no_finance_approver: false });
    render(<MemoryRouter><UserManagementPage /></MemoryRouter>);
    const [trigger] = await screen.findAllByRole("button", { name: /Invite User/ });
    fireEvent.click(trigger);
    expect(await screen.findAllByText(/Finance Approver/)).not.toHaveLength(0);
  });
});

describe("Edit-user role picker", () => {
  const users = [
    { id: 7, first_name: "Ada", last_name: "Lovelace", email: "ada@example.com", role: "billing_admin", is_active: true, status: "active" },
    { id: 8, first_name: "Olu", last_name: "Admin", email: "olu@example.com", role: "org_admin", is_active: true, status: "active" },
  ];
  const options = async (rowIndex) => {
    render(<MemoryRouter><UserManagementPage /></MemoryRouter>);
    const edits = await screen.findAllByRole("button", { name: "Edit user" });
    fireEvent.click(edits[rowIndex]);
    const dialog = await screen.findByRole("dialog", { name: /Edit User/ });
    const select = within(dialog).getAllByRole("combobox").find((s) => [...s.options].some((o) => o.value === "billing_admin"));
    return [...select.options].map((o) => o.value);
  };
  beforeEach(async () => {
    const svc = await import("../../service/userManagementService");
    svc.listUsers.mockResolvedValue({ users, total: 2 });
  });

  it("offers only what an Org Admin may assign", async () => {
    m.status.mockResolvedValue({ warn_no_finance_approver: false, assignable_roles: ["billing_admin", "finance_approver", "auditor"] });
    expect(await options(0)).toEqual(["billing_admin", "finance_approver", "auditor"]);
  });

  it("keeps the person's current role in the list so it is never blank, but offers nothing else", async () => {
    m.status.mockResolvedValue({ warn_no_finance_approver: false, assignable_roles: ["billing_admin", "finance_approver", "auditor"] });
    const opts = await options(1);
    expect(opts).toEqual(["org_admin", "billing_admin", "finance_approver", "auditor"]);
    expect(opts).not.toContain("super_admin");
  });

  it("never offers the full role list while the server's list is unknown", async () => {
    m.status.mockRejectedValue(new Error("down"));
    expect(await options(0)).toEqual(["billing_admin", "finance_approver", "auditor"]);
  });
});
