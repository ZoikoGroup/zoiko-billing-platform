import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Smoke tests for the Invite User dialog on /organization-admin/users.

const m = vi.hoisted(() => ({ inviteUser: vi.fn(), updateUser: vi.fn(), users: [] }));
vi.mock("../../service/userManagementService", () => ({
  listUsers: vi.fn(() => Promise.resolve({ users: m.users, total: m.users.length })),
  getUserSummary: vi.fn(() => Promise.resolve({ total: 0, active: 0, pending: 0, suspended: 0, invited: 0 })),
  inviteUser: (...a) => m.inviteUser(...a),
  updateUser: (...a) => m.updateUser(...a), deactivateUser: vi.fn(), resendInvite: vi.fn(),
}));
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 1, role: "org_admin" } }) }));

import UserManagementPage from "./UserManagementPage";

beforeEach(() => {
  vi.clearAllMocks();
  m.users = [];
  m.inviteUser.mockResolvedValue({ id: 5, invite_email_sent: true });
});
afterEach(() => cleanup());

const openInvite = async () => {
  render(<MemoryRouter><UserManagementPage /></MemoryRouter>);
  const [trigger] = await screen.findAllByRole("button", { name: /Invite User/ });
  fireEvent.click(trigger);
  return screen.findByRole("dialog", { name: "Invite User" });
};

describe("Invite User dialog", () => {
  it("Send Invite calls inviteUser with the form and closes", async () => {
    const dialog = await openInvite();
    // Labels aren't tied to inputs: first name, last name, email, phone.
    const [first, last, email] = within(dialog).getAllByRole("textbox");
    fireEvent.change(first, { target: { value: "Ada" } });
    fireEvent.change(last, { target: { value: "Lovelace" } });
    fireEvent.change(email, { target: { value: "ada@example.com" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send Invite" }));

    await waitFor(() => expect(m.inviteUser).toHaveBeenCalledWith(
      expect.objectContaining({ first_name: "Ada", last_name: "Lovelace", email: "ada@example.com", send_invite: true })
    ));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Invite User" })).toBeNull());
  });

  it("Cancel closes without inviting", async () => {
    const dialog = await openInvite();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Invite User" })).toBeNull());
    expect(m.inviteUser).not.toHaveBeenCalled();
  });
});

describe("BUG-23 phone length", () => {
  const person = { id: 7, first_name: "Ada", last_name: "Lovelace", email: "ada@example.com", phone: "", role: "billing_admin", is_active: true, status: "active" };
  const openEdit = async () => {
    m.users = [person];
    m.updateUser.mockResolvedValue({});
    render(<MemoryRouter><UserManagementPage /></MemoryRouter>);
    const [trigger] = await screen.findAllByRole("button", { name: /^Edit/ });
    fireEvent.click(trigger);
    return screen.findByRole("dialog", { name: "Edit User" });
  };

  it("Edit User explains a number that is too long and does not save it", async () => {
    const dialog = await openEdit();
    fireEvent.change(within(dialog).getByLabelText("Phone"), { target: { value: "+91 987654321098765432" } });
    expect(within(dialog).getByRole("alert")).toHaveTextContent("India (+91) phone numbers must have 10 digits");
    fireEvent.click(within(dialog).getByRole("button", { name: "Save Changes" }));
    expect(m.updateUser).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByLabelText("Phone"), { target: { value: "+91 98765 43210" } });
    expect(within(dialog).queryByRole("alert")).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: "Save Changes" }));
    await waitFor(() => expect(m.updateUser).toHaveBeenCalledWith(7, expect.objectContaining({ phone: "+91 98765 43210" })));
  });

  it("Invite User does not send a number that is too long", async () => {
    const dialog = await openInvite();
    const [first, last, email] = within(dialog).getAllByRole("textbox");
    fireEvent.change(first, { target: { value: "Ada" } });
    fireEvent.change(last, { target: { value: "Lovelace" } });
    fireEvent.change(email, { target: { value: "ada@example.com" } });
    fireEvent.change(within(dialog).getByLabelText("Phone (optional)"), { target: { value: "98765432109876" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send Invite" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("at most 12 digits");
    expect(m.inviteUser).not.toHaveBeenCalled();
  });
});

describe("BUG-28, BUG-29, BUG-30 Invite User fields", () => {
  const GOOD = { "First name *": "Ada", "Last name *": "Lovelace", "Email *": "ada@example.com", "Phone (optional)": "" };
  const fillAndSend = async (over) => {
    const dialog = await openInvite();
    for (const [label, value] of Object.entries({ ...GOOD, ...over })) {
      fireEvent.change(within(dialog).getByLabelText(label), { target: { value } });
    }
    fireEvent.click(within(dialog).getByRole("button", { name: "Send Invite" }));
    return dialog;
  };

  it.each([
    ["First name *", "11111111111111", /First name can only contain letters/],
    ["First name *", "@@####sss", /First name can only contain letters/],
    ["First name *", "Ada\u{1F600}", /First name can only contain letters/],
    ["Last name *", "L0velace", /Last name can only contain letters/],
    ["Phone (optional)", "12345", /Enter a valid phone number/],
    ["Email *", "1111111111111", /Enter a valid email address/],
    ["Email *", "ada@gmial.com", /looks misspelled/],
  ])("%s %s is explained and not sent", async (label, value, message) => {
    const dialog = await fillAndSend({ [label]: value });
    expect(within(dialog).getByText(message)).toBeInTheDocument();
    expect(within(dialog).getByLabelText(label)).toHaveAttribute("aria-invalid", "true");
    expect(m.inviteUser).not.toHaveBeenCalled();
  });

  it("accepts real names from any script", async () => {
    await fillAndSend({ "First name *": "\u0930\u093f\u092f\u093e", "Last name *": "O'Brien-M\u00fcller Jr." });
    await waitFor(() => expect(m.inviteUser).toHaveBeenCalled());
  });

  it("the email is checked when the field is left", async () => {
    const dialog = await openInvite();
    const email = within(dialog).getByLabelText("Email *");
    fireEvent.change(email, { target: { value: "111" } });
    expect(within(dialog).queryByText(/valid email/)).toBeNull();
    fireEvent.blur(email);
    expect(within(dialog).getByText(/valid email/)).toBeInTheDocument();
  });

  it("Edit User sends only what changed, so an older odd name doesn't block it", async () => {
    m.users = [{ id: 7, first_name: "Admin1", last_name: "X", email: "a@example.com", phone: "", role: "billing_admin", is_active: true }];
    m.updateUser.mockResolvedValue({});
    render(<MemoryRouter><UserManagementPage /></MemoryRouter>);
    fireEvent.click((await screen.findAllByRole("button", { name: /^Edit/ }))[0]);
    const dialog = await screen.findByRole("dialog", { name: "Edit User" });
    fireEvent.change(within(dialog).getByLabelText("Phone"), { target: { value: "+91 98765 43210" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save Changes" }));
    await waitFor(() => expect(m.updateUser).toHaveBeenCalledWith(7, { phone: "+91 98765 43210" }));
  });
});
