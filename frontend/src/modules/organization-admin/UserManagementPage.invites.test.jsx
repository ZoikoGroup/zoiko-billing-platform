import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Item 284 (look-alike email warning) and item 285 (revoke an invitation).
const svc = vi.hoisted(() => ({
  listUsers: vi.fn(), getUserSummary: vi.fn(), getApproverStatus: vi.fn(), inviteUser: vi.fn(),
  updateUser: vi.fn(), deactivateUser: vi.fn(), resendInvite: vi.fn(), revokeInvite: vi.fn(),
}));
vi.mock("../../service/userManagementService", () => svc);
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 1 } }) }));

import UserManagementPage from "./UserManagementPage";
import { lookAlikeDomain } from "../../utils/credential-rules";

const person = (id, first, over) => ({ id, first_name: first, last_name: "Person", email: `${first.toLowerCase()}@example.com`, role: "auditor",
  is_active: true, is_verified: false, last_login_at: null, ...over });

beforeEach(() => {
  Object.values(svc).forEach((f) => f.mockReset());
  svc.listUsers.mockResolvedValue({ total: 3, users: [person(7, "Pending"), person(8, "Taken", { is_active: false }),
    person(9, "Joined", { is_verified: true, last_login_at: "2026-12-01T00:00:00Z" })] });
  svc.getUserSummary.mockResolvedValue({ total: 3, active: 1, invited: 1, suspended: 1 });
  svc.getApproverStatus.mockResolvedValue({ email_domains: ["northwind.example"] });
  svc.inviteUser.mockResolvedValue({ invite_email_sent: true });
  svc.revokeInvite.mockResolvedValue({});
});

describe("lookAlikeDomain", () => {
  const own = ["zoikogroup.com"];
  it.each([["venu@zoikogorup.com", "zoikogroup.com"], ["a@zoikogroup.co", "zoikogroup.com"], ["a@zoikgroup.com", "zoikogroup.com"], ["a@ZOIKOGR0UP.com", "zoikogroup.com"],
    ["a@zoikogroup.com", null], ["a@mail.zoikogroup.com", null], ["a@another-company.com", null], ["a@", null], ["", null]])("%s -> %s", (email, expected) => {
    expect(lookAlikeDomain(email, own)).toBe(expected);
  });
  it("leaves short names alone and copes with no domains", () => {
    expect(lookAlikeDomain("a@abd.com", ["abc.com"])).toBeNull();
    expect(lookAlikeDomain("a@acme.com", undefined)).toBeNull();
  });
});

async function fillInvite(email) {
  render(<UserManagementPage />);
  await screen.findByText("Pending Person");
  fireEvent.click(screen.getByRole("button", { name: "Invite User" }));
  const box = screen.getByRole("dialog");
  fireEvent.change(within(box).getByLabelText(/First name/), { target: { value: "Venu" } });
  fireEvent.change(within(box).getByLabelText(/Last name/), { target: { value: "Rao" } });
  fireEvent.change(within(box).getByLabelText(/Email/), { target: { value: email } });
  return box;
}

describe("item 317: the reply to an invitation", () => {
  const RECORDED = "Invitation recorded. If the person can be invited, they'll get an email.";
  it.each([[{ invite_email_sent: null }], [{ invite_email_sent: true }], [{ invite_email_sent: false }]])("is the same whatever the server knows (%j)", async (answer) => {
    svc.inviteUser.mockResolvedValue(answer);
    const box = await fillInvite("venu@northwind.example");
    fireEvent.click(within(box).getByRole("button", { name: "Send Invite" }));
    expect(await screen.findByText(RECORDED)).toBeInTheDocument();
  });
});

describe("inviting a look-alike address", () => {
  it("warns before anything is sent; the admin can still send", async () => {
    const box = await fillInvite("venu@nortwhind.example");
    fireEvent.click(within(box).getByRole("button", { name: "Send Invite" }));
    expect(await within(box).findByTestId("look-alike-warning")).toHaveTextContent("nortwhind.example looks like northwind.example. Check the spelling.");
    expect(svc.inviteUser).not.toHaveBeenCalled();
    fireEvent.click(within(box).getByRole("button", { name: "Send anyway" }));
    await waitFor(() => expect(svc.inviteUser).toHaveBeenCalledWith(expect.objectContaining({ email: "venu@nortwhind.example" })));
  });

  it("corrects the address in one click; the organization's own domain has no warning", async () => {
    const box = await fillInvite("venu@nortwhind.example");
    fireEvent.blur(within(box).getByLabelText(/Email/));
    fireEvent.click(await within(box).findByRole("button", { name: "Use northwind.example" }));
    expect(within(box).queryByTestId("look-alike-warning")).toBeNull();
    fireEvent.click(within(box).getByRole("button", { name: "Send Invite" }));
    await waitFor(() => expect(svc.inviteUser).toHaveBeenCalledWith(expect.objectContaining({ email: "venu@northwind.example" })));
  });
});

describe("revoking an invitation", () => {
  it("is offered with Resend only while the invitation is pending, and asks first", async () => {
    render(<UserManagementPage />);
    const row = (name) => screen.getByText(name).closest("tr");
    await screen.findByText("Pending Person");
    expect(within(row("Pending Person")).getByRole("button", { name: "Resend invitation" })).toBeInTheDocument();
    expect(row("Taken Person")).toHaveTextContent("Invite revoked");
    for (const n of ["Taken Person", "Joined Person"]) expect(within(row(n)).queryByRole("button", { name: "Revoke invite" })).toBeNull();
    fireEvent.click(within(row("Pending Person")).getByRole("button", { name: "Revoke invite" }));
    expect(svc.revokeInvite).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Revoke invite" }));
    await waitFor(() => expect(svc.revokeInvite).toHaveBeenCalledWith(7));
    expect(await screen.findByText(/was revoked. Its link no longer works/)).toBeInTheDocument();
  });
});

describe("items 332 and 337: roles and pending invitations", () => {
  it("says who adds an Org Admin, under the role list", async () => {
    const box = await fillInvite("venu@northwind.example");
    expect(within(box).getByText("Org Admin is added by Zoiko. Ask your Zoiko contact.")).toBeInTheDocument();
    expect(within(box).queryByRole("option", { name: /Admin/, selected: false })?.value).not.toBe("org_admin");
  });

  it("shows a role chip with what the role can do, by keyboard too, and when the invitation was sent", async () => {
    const sent = new Date(Date.now() - 2 * 86400000).toISOString().slice(0, 19);
    svc.listUsers.mockResolvedValue({ total: 2, users: [person(7, "Pending", { invite_sent_at: sent, role: "finance_approver" }), person(9, "Joined", { is_verified: true, role: "org_admin" })] });
    render(<UserManagementPage />);
    const row = (await screen.findByText("Pending Person")).closest("tr");
    expect(row).toHaveTextContent("Invited, not accepted yet (sent 2 days ago)");
    const chip = within(row).getByRole("button", { name: "Finance Approver" });
    expect(within(row).queryByRole("tooltip")).toBeNull();
    fireEvent.focus(chip);
    expect(within(row).getByRole("tooltip")).toHaveTextContent(/approves credit notes/);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(within(row).queryByRole("tooltip")).toBeNull();
    expect(screen.getByRole("button", { name: "Org Admin" })).toHaveAttribute("data-role", "org_admin");
  });
});
