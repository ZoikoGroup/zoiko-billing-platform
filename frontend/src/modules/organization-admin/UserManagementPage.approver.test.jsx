import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";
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
    m.status.mockResolvedValue({ warn_no_finance_approver: true, message: "Approvals will go to Zoiko until you add a Finance Approver." });
    render(<MemoryRouter><UserManagementPage /></MemoryRouter>);
    expect(await screen.findByTestId("no-finance-approver-warning")).toHaveTextContent("Approvals will go to Zoiko");
  });

  it("shows no warning once there is one", async () => {
    m.status.mockResolvedValue({ warn_no_finance_approver: false });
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
