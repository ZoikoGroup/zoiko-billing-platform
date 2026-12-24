import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { current, svc, run } = vi.hoisted(() => ({
  current: { user: { id: 1, role: "super_admin", platform_role: "platform_administrator" } },
  svc: {
    getStaffInviteConfig: vi.fn(), listStaffInvites: vi.fn(), requestStaffInvite: vi.fn(), approveStaffInvite: vi.fn(),
    rejectStaffInvite: vi.fn(), withdrawStaffInvite: vi.fn(), createStaffSetupLink: vi.fn(), copyStaffInviteLink: vi.fn(), resendStaffInvite: vi.fn(), setStaffActive: vi.fn(), listPlatformUsers: vi.fn(), getApprovalReadiness: vi.fn(() => Promise.resolve({ checks: [], can_approve_own_items: false })),
  },
  run: vi.fn(),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("../../service/staffInviteService", () => svc);
vi.mock("../../service/platformRoleService", () => ({ listPlatformUsers: (...a) => svc.listPlatformUsers(...a) }));
const mfaFlags = vi.hoisted(() => ({ staffRequired: true }));
vi.mock("../../service/mfaSettings", () => ({ useMfaSettings: () => ({ tenantEnabled: true, staffRequired: mfaFlags.staffRequired, loaded: true }) }));
vi.mock("../tax-control-center/shared", () => ({ useStepUp: () => ({ run, modal: null }) }));

import PlatformStaffPage from "./PlatformStaffPage";
import { PLATFORM_ROLE_LABELS as L } from "../../config/roles";

const CONFIG = { allowed_domains: ["zoikogroup.com"], roles: ["auditor", "tax_reviewer", "tax_publisher"],
  conflicts: [{ roles: ["tax_publisher", "tax_reviewer"], reason: "A reviewer proposes and a publisher approves; never the same person." }] };
const mount = () => render(<MemoryRouter><PlatformStaffPage /></MemoryRouter>);

describe("Zoiko staff page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    svc.getStaffInviteConfig.mockResolvedValue(CONFIG);
    svc.listStaffInvites.mockResolvedValue({ invites: [
      { id: 10, first_name: "Asha", last_name: "Rao", email: "asha@zoikogroup.com", roles: ["auditor"], status: "pending", requested_by: 2 },
      { id: 11, first_name: "Bo", last_name: "Li", email: "bo@zoikogroup.com", roles: ["auditor"], status: "pending", requested_by: 1 },
    ] });
    svc.listPlatformUsers.mockResolvedValue({ users: [
      { id: 1, email: "me@zoikogroup.com", role: "super_admin", is_active: true, is_verified: true },
      { id: 5, email: "new@zoikogroup.com", role: "super_admin", is_active: true, is_verified: false },
    ] });
    run.mockImplementation((fn) => fn({ code: "123456" }));
  });
  afterEach(cleanup);

  it("the header follows SUPER_ADMIN_MFA_REQUIRED: MFA words only while it is on", async () => {
    mount();
    expect(await screen.findByText(/approves it with MFA before any email is sent\. The new person must set up MFA/)).toBeInTheDocument();
    cleanup();
    mfaFlags.staffRequired = false;
    mount();
    expect(await screen.findByText("Invite a colleague as a Super Admin. A second Platform Administrator approves it before any email is sent.")).toBeInTheDocument();
    expect(screen.queryByText(/MFA before any email/)).toBeNull();
    mfaFlags.staffRequired = true;
  });

  it("Copy password setup link: other active staff only (never yourself), shows the link once with the private-sending warning", async () => {
    svc.createStaffSetupLink.mockResolvedValue({ link: "https://x.test/reset-password?token=abc", email: "new@zoikogroup.com", email_sent: true });
    mount();
    await screen.findByText("Staff accounts");
    expect(screen.queryByRole("button", { name: "Copy password setup link for me@zoikogroup.com" })).toBeNull();      // your own account: Forgot password
    fireEvent.click(screen.getByRole("button", { name: "Copy password setup link for new@zoikogroup.com" }));
    expect(await screen.findByLabelText("Setup link")).toHaveValue("https://x.test/reset-password?token=abc");
    expect(svc.createStaffSetupLink).toHaveBeenCalledWith(5);
    expect(screen.getByTestId("setup-link-warning")).toHaveTextContent("Send this link privately (not in a group). It works once and expires in 24 hours.");
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByLabelText("Setup link")).toBeNull();                       // dropped on close
  });

  it("a refused link shows the server's plain reason and no dialog", async () => {
    svc.createStaffSetupLink.mockRejectedValue({ detail: "This account is deactivated. Reactivate it before creating a setup link." });
    mount();
    await screen.findByText("Staff accounts");
    fireEvent.click(screen.getByRole("button", { name: "Copy password setup link for new@zoikogroup.com" }));
    expect(await screen.findByText(/This account is deactivated/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Setup link")).toBeNull();
  });

  it("Copy invite link appears only on an approved invitation that has an account", async () => {
    svc.listStaffInvites.mockResolvedValue({ invites: [
      { id: 10, first_name: "Asha", last_name: "Rao", email: "asha@zoikogroup.com", roles: ["auditor"], status: "pending", requested_by: 2 },
      { id: 12, first_name: "Cy", last_name: "Dee", email: "cy@zoikogroup.com", roles: ["auditor"], status: "approved", requested_by: 2, user_id: 7 },
    ] });
    svc.copyStaffInviteLink.mockResolvedValue({ link: "https://x.test/accept-invite?token=zzz", email: "cy@zoikogroup.com" });
    mount();
    await screen.findByText("Staff accounts");
    expect(screen.queryByRole("button", { name: "Copy invite link for asha@zoikogroup.com" })).toBeNull();           // pending: not yet
    fireEvent.click(screen.getByRole("button", { name: "Copy invite link for cy@zoikogroup.com" }));
    expect(await screen.findByLabelText("Link to send")).toHaveValue("https://x.test/accept-invite?token=zzz");
    expect(svc.copyStaffInviteLink).toHaveBeenCalledWith(12);
  });

  it("only a platform administrator sees it", () => {
    current.user = { id: 1, role: "super_admin", platform_role: "auditor" };
    mount();
    expect(screen.getByRole("alert")).toHaveTextContent("Only a Platform Administrator");
    expect(svc.getStaffInviteConfig).not.toHaveBeenCalled();
    current.user = { id: 1, role: "super_admin", platform_role: "platform_administrator" };
  });

  it("shows the allowed domains and blocks conflicting roles with the reason", async () => {
    mount();
    expect(await screen.findByText(/Company email only: @zoikogroup\.com/)).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(L.tax_reviewer)); fireEvent.click(screen.getByLabelText(L.tax_publisher));
    expect(screen.getByRole("alert")).toHaveTextContent("never the same person");
    expect(screen.getByRole("button", { name: "Request invitation" })).toBeDisabled();
  });

  it("requests an invitation", async () => {
    svc.requestStaffInvite.mockResolvedValue({ id: 12 });
    mount();
    await screen.findByText("Invite Zoiko staff", { selector: "h2" });
    fireEvent.change(screen.getByLabelText("First name"), { target: { value: "Cy" } });
    fireEvent.change(screen.getByLabelText("Last name"), { target: { value: "Dee" } });
    fireEvent.change(screen.getByLabelText("Company email"), { target: { value: "cy@zoikogroup.com" } });
    fireEvent.click(screen.getByLabelText(L.auditor));
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "Joins the audit team" } });
    fireEvent.click(screen.getByRole("button", { name: "Request invitation" }));
    await waitFor(() => expect(svc.requestStaffInvite).toHaveBeenCalledWith({ first_name: "Cy", last_name: "Dee", email: "cy@zoikogroup.com", roles: ["auditor"], reason: "Joins the audit team" }));
  });

  it("owner bootstrap: only when the server says so, asks the question, needs a reason, then MFA, and is labelled", async () => {
    svc.getStaffInviteConfig.mockResolvedValue({ ...CONFIG, owner_bootstrap_available: true });
    svc.approveStaffInvite.mockResolvedValue({ email_sent: true });
    mount();
    await screen.findByText("bo@zoikogroup.com");
    fireEvent.click(screen.getByRole("button", { name: "Approve it myself" }));               // only on my own request (id 11)
    expect(screen.getByTestId("owner-self-approval-question")).toHaveTextContent("You are the only Platform Administrator. Approve this yourself?");
    const yes = screen.getByRole("button", { name: "Yes, approve it myself" });
    expect(yes).toBeDisabled();                                                                 // a reason is required
    expect(svc.approveStaffInvite).not.toHaveBeenCalled();
    fireEvent.change(document.getElementById("owner-reason"), { target: { value: "Bootstrapping the first colleague" } });
    fireEvent.click(yes);
    await waitFor(() => expect(svc.approveStaffInvite).toHaveBeenCalledWith(11, { code: "123456", owner_self_approve: true, reason: "Bootstrapping the first colleague" }));
  });

  it("an email that already belongs to a staff account is shown under the email field, and the form is kept", async () => {
    svc.requestStaffInvite.mockRejectedValue({ status: 409, code: "STAFF_EMAIL_EXISTS", message: "Something else" });
    mount();
    await screen.findByText("Invite Zoiko staff", { selector: "h2" });
    fireEvent.change(screen.getByLabelText("First name"), { target: { value: "Cy" } });
    fireEvent.change(screen.getByLabelText("Last name"), { target: { value: "Dee" } });
    fireEvent.change(screen.getByLabelText(/Company email/), { target: { value: "Cy@Zoikogroup.com" } });
    fireEvent.click(screen.getByLabelText(L.auditor));
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "Joins the audit team" } });
    fireEvent.click(screen.getByRole("button", { name: "Request invitation" }));
    const inline = await screen.findByText("This email already belongs to a Zoiko staff account.");
    expect(inline).toHaveAttribute("id", "staff-invite-email-error");
    expect(screen.getByLabelText(/Company email/)).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText(/Company email/)).toHaveValue("Cy@Zoikogroup.com");           // nothing typed is lost
    expect(screen.getByLabelText("First name")).toHaveValue("Cy");
    expect(screen.queryByText("Try again")).toBeNull();                                          // no full-page error state
    fireEvent.change(screen.getByLabelText(/Company email/), { target: { value: "cy2@zoikogroup.com" } });
    expect(screen.queryByText("This email already belongs to a Zoiko staff account.")).toBeNull();   // cleared when edited
  });

  it("without the owner flag there is no self-approval button", async () => {
    mount();
    await screen.findByText("bo@zoikogroup.com");
    expect(screen.queryByRole("button", { name: "Approve it myself" })).toBeNull();
    expect(screen.getByText("Another administrator must approve.")).toBeInTheDocument();
  });

  it("shows an owner self-approved invitation as such", async () => {
    svc.listStaffInvites.mockResolvedValue({ invites: [
      { id: 12, first_name: "Cy", last_name: "Dee", email: "cy@zoikogroup.com", roles: ["auditor"], status: "approved", requested_by: 1, decided_by: 1, owner_self_approved: true },
    ] });
    mount();
    expect(await screen.findByText("Owner self-approved (sole admin)")).toBeInTheDocument();
  });

  it("offers approval only on someone else's request, and goes through the MFA step", async () => {
    svc.approveStaffInvite.mockResolvedValue({ email_sent: true });
    mount();
    await screen.findByText("asha@zoikogroup.com");
    expect(screen.getAllByRole("button", { name: "Approve with MFA" })).toHaveLength(1);           // not on my own request (id 11)
    expect(screen.getByText("Another administrator must approve.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve with MFA" }));
    await waitFor(() => expect(svc.approveStaffInvite).toHaveBeenCalledWith(10, { code: "123456" }));
    expect(run).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(/invitation email was sent/)).toBeInTheDocument();
  });

  it("deactivation asks for a reason and cannot target yourself", async () => {
    svc.setStaffActive.mockResolvedValue({});
    vi.spyOn(window, "prompt").mockReturnValue("Left the company");
    mount();
    await screen.findByText("new@zoikogroup.com");
    expect(screen.queryByLabelText("Deactivate me@zoikogroup.com")).toBeNull();
    fireEvent.click(screen.getByLabelText("Deactivate new@zoikogroup.com"));
    await waitFor(() => expect(svc.setStaffActive).toHaveBeenCalledWith(5, false, "Left the company"));
    expect(screen.getByText("Invited (MFA not set up yet)")).toBeInTheDocument();
  });
});
