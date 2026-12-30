import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const m = vi.hoisted(() => ({ invite: vi.fn(), resend: vi.fn(), use: vi.fn(), release: vi.fn(), off: vi.fn(), help: vi.fn() }));
vi.mock("../../service/orgAdminInviteService", () => ({ inviteOrgAdmin: (...a) => m.invite(...a), resendOrgAdminInvite: (...a) => m.resend(...a),
  checkEmailUse: (...a) => m.use(...a), releaseEmail: (...a) => m.release(...a), deactivateOrgAdmin: (...a) => m.off(...a) }));
vi.mock("../../service/reasonHelpService", () => ({ getReasonHelp: (...a) => m.help(...a) }));
import OrgAdmins from "./OrgAdmins";

beforeEach(() => { vi.clearAllMocks(); m.use.mockResolvedValue({ in_use: false }); m.help.mockResolvedValue({}); });
afterEach(cleanup);
const admin = (over) => ({ id: 3, first_name: "Lennox", last_name: "Hale", email: "lennox@example.com", role: "org_admin", is_active: true, is_verified: true, last_login_at: "2026-12-01T09:00:00", ...over });
const show = (props) => render(<MemoryRouter><OrgAdmins organizationId="9" orgName="Zoiko Group" {...props} /></MemoryRouter>);
async function fill(button, email = "mia@example.com") {
  fireEvent.click(screen.getByRole("button", { name: button }));
  const d = await screen.findByRole("dialog");
  fireEvent.change(within(d).getByLabelText(/First name/), { target: { value: "Mia" } });
  fireEvent.change(within(d).getByLabelText(/Email/), { target: { value: email } });
  return d;
}

it("item 278: invites the first Org Admin by email", async () => {
  m.invite.mockResolvedValue({ email: "mia@example.com", invite_email_sent: true });
  const changed = vi.fn();
  show({ administrators: [], onChanged: changed });
  fireEvent.click(screen.getByRole("button", { name: "Invite the first Org Admin" }));
  fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Send the invite" }));
  expect(m.invite).not.toHaveBeenCalled();
  cleanup();
  show({ administrators: [], onChanged: changed });
  const d = await fill("Invite the first Org Admin");
  fireEvent.click(within(d).getByRole("button", { name: "Send the invite" }));
  await waitFor(() => expect(m.invite).toHaveBeenCalledWith("9", { email: "mia@example.com", first_name: "Mia", last_name: "", handover_from: [] }));
  expect(await screen.findByText(/Invite sent to mia@example.com/)).toBeInTheDocument();
  expect(changed).toHaveBeenCalled();
});

it("offers Resend until the invite is used, says when it was sent, and when the email failed", async () => {
  m.resend.mockResolvedValue({ email_sent: false });
  const two = new Date(Date.now() - 2 * 86400000).toISOString().slice(0, 19);
  show({ administrators: [admin({ is_verified: false, last_login_at: null, invite_sent_at: two })] });
  expect(screen.getByText("Invited, not accepted yet (sent 2 days ago)")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Resend the invite" }));
  expect(await screen.findByText(/could not be delivered/)).toBeInTheDocument();
  cleanup();
  show({ administrators: [admin()] });
  expect(screen.queryByRole("button", { name: "Resend the invite" })).toBeNull();
});

it("item 332: adding another Org Admin says who they take over from; the person can untick it", async () => {
  m.invite.mockResolvedValue({ email: "mia@example.com", invite_email_sent: true });
  show({ administrators: [admin()] });
  let d = await fill("Add Org Admin");
  expect(within(d).getByRole("checkbox", { name: /Suggest deactivating Lennox Hale/ })).toBeChecked();
  fireEvent.click(within(d).getByRole("button", { name: "Send the invite" }));
  await waitFor(() => expect(m.invite).toHaveBeenLastCalledWith("9", expect.objectContaining({ handover_from: [3] })));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  d = await fill("Add Org Admin");
  fireEvent.click(within(d).getByRole("checkbox"));
  fireEvent.click(within(d).getByRole("button", { name: "Send the invite" }));
  await waitFor(() => expect(m.invite).toHaveBeenLastCalledWith("9", expect.objectContaining({ handover_from: [] })));
});

it("item 332: suggests deactivating the previous one; only a click with a reason does it, and a refusal is shown", async () => {
  const suggestion = "Mia Stone has taken over as Org Admin and has logged in.";
  m.help.mockResolvedValue({ token: "t", suggestion });
  m.off.mockRejectedValueOnce(new Error("This is the organization's only active Org Admin.")).mockResolvedValue({});
  const handovers = [{ previous: { id: 3, name: "Lennox Hale", email: "lennox@example.com" }, new: { id: 4, name: "Mia Stone", email: "mia@example.com" } }];
  show({ administrators: [admin(), admin({ id: 4 })], handovers });
  for (const words of [/only active Org Admin/, /Lennox Hale can no longer log in/]) {
    fireEvent.click(screen.getByRole("button", { name: "Deactivate previous Org Admin (Lennox Hale, lennox@example.com)" }));
    const d = await screen.findByRole("dialog");
    expect(m.help).toHaveBeenLastCalledWith({ staff: true, action: "deactivate", type: "org_admin", ids: [3] });
    expect(within(d).getByRole("button", { name: "Deactivate" })).toBeDisabled();
    fireEvent.click(await within(d).findByRole("button", { name: "Use this reason" }));
    fireEvent.click(within(d).getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText(words)).toBeInTheDocument();
  }
  expect(m.off).toHaveBeenLastCalledWith(3, suggestion);
});

it("item 336: an email in use is said before sending, and a closed account's email can be released there", async () => {
  m.use.mockResolvedValue({ in_use: true, message: "A deactivated account at Old Co (Auditor) still holds this email.", account: { id: 8, email: "mia@example.com", organization_id: 2, organization_name: "Old Co", is_active: false } });
  m.release.mockResolvedValue({}); m.invite.mockResolvedValue({ email: "mia@example.com", invite_email_sent: true });
  show({ administrators: [] });
  const d = await fill("Invite the first Org Admin");
  fireEvent.click(within(d).getByRole("button", { name: "Send the invite" }));
  expect(await within(d).findByRole("alert")).toHaveTextContent("A deactivated account at Old Co");
  expect(m.invite).not.toHaveBeenCalled();
  fireEvent.click(within(d).getByRole("button", { name: "Release email" }));
  const go = within(d).getByRole("button", { name: "Release email" });
  fireEvent.change(within(d).getByLabelText(/Reason/), { target: { value: "Moves to Zoiko Group" } });
  expect(go).toBeDisabled();
  fireEvent.click(within(d).getByRole("checkbox", { name: /can't be opened again/ }));
  fireEvent.click(go);
  await waitFor(() => expect(m.release).toHaveBeenCalledWith(8, "Moves to Zoiko Group"));
  expect(await within(d).findByText(/is free now/)).toBeInTheDocument();
  m.use.mockResolvedValue({ in_use: false });
  fireEvent.click(within(d).getByRole("button", { name: "Send the invite" }));
  await waitFor(() => expect(m.invite).toHaveBeenCalled());
});

it("item 336: an active account can't be released from here; its organization is linked, and typing another email clears the notice", async () => {
  m.use.mockResolvedValue({ in_use: true, message: "This email already belongs to an active account.", account: { id: 8, email: "mia@example.com", organization_id: 2, organization_name: "Old Co", is_active: true } });
  show({ administrators: [] });
  const d = await fill("Invite the first Org Admin");
  fireEvent.blur(within(d).getByLabelText(/Email/));
  expect(await within(d).findByRole("link", { name: "Open Old Co" })).toHaveAttribute("href", "/super-admin/organizations/2");
  expect(within(d).queryByRole("button", { name: "Release email" })).toBeNull();
  fireEvent.change(within(d).getByLabelText(/Email/), { target: { value: "mia2@example.com" } });
  expect(within(d).queryByTestId("email-in-use")).toBeNull();
});
