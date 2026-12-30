import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const m = vi.hoisted(() => ({ invite: vi.fn(), resend: vi.fn() }));
vi.mock("../../service/orgAdminInviteService", () => ({ inviteOrgAdmin: (...a) => m.invite(...a), resendOrgAdminInvite: (...a) => m.resend(...a) }));
import InviteFirstAdmin from "./InviteFirstAdmin";

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);
const admin = (over) => ({ id: 3, email: "mia@example.com", role: "org_admin", is_active: true, is_verified: true, ...over });

it("item 278: invites the first Org Admin by email", async () => {
  m.invite.mockResolvedValue({ email: "mia@example.com", invite_email_sent: true });
  const changed = vi.fn();
  render(<InviteFirstAdmin organizationId="9" orgName="Zoiko Group" administrators={[]} onChanged={changed} />);
  fireEvent.click(screen.getByRole("button", { name: "Invite the first Org Admin" }));
  const d = await screen.findByRole("dialog");
  fireEvent.click(within(d).getByRole("button", { name: "Send the invite" }));
  expect(m.invite).not.toHaveBeenCalled();
  fireEvent.change(within(d).getByLabelText(/First name/), { target: { value: "Mia" } });
  fireEvent.change(within(d).getByLabelText(/Email/), { target: { value: "mia@example.com" } });
  fireEvent.click(within(d).getByRole("button", { name: "Send the invite" }));
  await waitFor(() => expect(m.invite).toHaveBeenCalledWith("9", { email: "mia@example.com", first_name: "Mia", last_name: "" }));
  expect(await screen.findByText(/Invite sent to mia@example.com/)).toBeInTheDocument();
  expect(changed).toHaveBeenCalled();
});
it("offers Resend until the password is set, says when the email failed, and nothing afterwards", async () => {
  m.resend.mockResolvedValue({ email_sent: false });
  const { unmount } = render(<InviteFirstAdmin organizationId="9" orgName="Z" administrators={[admin({ is_verified: false })]} />);
  fireEvent.click(screen.getByRole("button", { name: "Resend the invite" }));
  expect(await screen.findByText(/could not be delivered/)).toBeInTheDocument();
  unmount();
  render(<InviteFirstAdmin organizationId="9" orgName="Z" administrators={[admin()]} />);
  expect(screen.queryByTestId("first-org-admin")).toBeNull();
});
