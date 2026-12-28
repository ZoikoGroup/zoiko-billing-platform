import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "../../test/a11y";

const { current, svc, run } = vi.hoisted(() => ({
  current: { user: { id: 1, role: "super_admin", platform_role: "platform_administrator" } },
  svc: {
    getStaffInviteConfig: vi.fn(), listStaffInvites: vi.fn(), requestStaffInvite: vi.fn(), approveStaffInvite: vi.fn(),
    rejectStaffInvite: vi.fn(), withdrawStaffInvite: vi.fn(), createStaffSetupLink: vi.fn(), copyStaffInviteLink: vi.fn(), resendStaffInvite: vi.fn(),
    setStaffActive: vi.fn(), listPlatformUsers: vi.fn(), getApprovalReadiness: vi.fn(),
    listRoleChanges: vi.fn(), approveRoleChange: vi.fn(), rejectRoleChange: vi.fn(), withdrawRoleChange: vi.fn(),
  },
  run: vi.fn(),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("../../service/staffInviteService", () => svc);
vi.mock("../../service/platformRoleService", () => ({
  listPlatformUsers: (...a) => svc.listPlatformUsers(...a), listRoleChanges: (...a) => svc.listRoleChanges(...a),
  approveRoleChange: (...a) => svc.approveRoleChange(...a), rejectRoleChange: (...a) => svc.rejectRoleChange(...a),
  withdrawRoleChange: (...a) => svc.withdrawRoleChange(...a),
}));
const mfaFlags = vi.hoisted(() => ({ staffRequired: true }));
vi.mock("../../service/mfaSettings", () => ({ useMfaSettings: () => ({ tenantEnabled: true, staffRequired: mfaFlags.staffRequired, loaded: true }) }));
vi.mock("../tax-control-center/shared", () => ({ useStepUp: () => ({ run, modal: null }) }));

import PlatformStaffPage from "./PlatformStaffPage";
import { PLATFORM_ROLE_LABELS as L } from "../../config/roles";

const ALL_ROLES = ["platform_administrator", "support_operator", "security_operator", "reliability_operator", "auditor", "finance_readonly",
  "tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory"];
const CONFIG = { allowed_domains: ["zoikogroup.com"], roles: ALL_ROLES,
  conflicts: [{ roles: ["tax_publisher", "tax_reviewer"], reason: "A reviewer proposes and a publisher approves; never the same person." }] };
const TWO_HOURS_AGO = new Date(Date.now() - 2 * 3600 * 1000 - 60 * 1000).toISOString();
const USERS = [
  { id: 1, email: "me@zoikogroup.com", first_name: "Pat", last_name: "Admin", role: "super_admin", is_active: true, platform_roles: ["platform_administrator"], last_login_at: TWO_HOURS_AGO },
  { id: 5, email: "new@zoikogroup.com", first_name: "Nia", last_name: "New", role: "super_admin", is_active: true, derived_status: "invited", platform_roles: ["auditor"], last_login_at: null },
  { id: 6, email: "b@zoikogroup.com", first_name: "Bea", last_name: "Admin", role: "super_admin", is_active: true, platform_roles: ["platform_administrator", "auditor"] },
  { id: 7, email: "gone@zoikogroup.com", first_name: "Old", last_name: "Hand", role: "super_admin", is_active: false, derived_status: "suspended", platform_roles: ["auditor"] },
];
const INVITES = [
  { id: 10, first_name: "Asha", last_name: "Rao", email: "asha@zoikogroup.com", roles: ["auditor"], status: "pending", requested_by: 2 },
  { id: 11, first_name: "Bo", last_name: "Li", email: "bo@zoikogroup.com", roles: ["auditor"], status: "pending", requested_by: 1 },
  { id: 12, first_name: "Cy", last_name: "Dee", email: "cy@zoikogroup.com", roles: ["auditor"], status: "approved", requested_by: 2, user_id: 9 },
  { id: 13, first_name: "Wes", last_name: "Drawn", email: "wes@zoikogroup.com", roles: ["platform_administrator"], status: "withdrawn", requested_by: 1 },
  { id: 14, first_name: "Rex", last_name: "Jected", email: "rex@zoikogroup.com", roles: ["auditor"], status: "rejected", requested_by: 2 },
];
const READINESS = { checks: [], can_approve_own_items: false, other_active_platform_admins: [{ email: "b@zoikogroup.com" }], pending_invites: [] };

function Where() { const l = useLocation(); return <p data-testid="where">{`${l.pathname}${l.search}`}</p>; }
const mount = () => render(
  <MemoryRouter initialEntries={["/super-admin/zoiko-staff"]}>
    <Routes>
      <Route path="/super-admin/zoiko-staff" element={<PlatformStaffPage />} />
      <Route path="*" element={<Where />} />
    </Routes>
  </MemoryRouter>,
);
const accounts = () => screen.getByRole("table", { name: "Zoiko staff accounts" });
const rowOf = (email) => within(accounts()).getByText(email).closest("tr");
const openMenu = (email) => fireEvent.click(screen.getByRole("button", { name: `Actions for ${email}` }));
const openPanel = async (mounted = false) => {
  if (!mounted) mount();
  fireEvent.click(await screen.findByRole("button", { name: "Invite staff" }));
  return screen.findByRole("dialog", { name: "Invite staff" });
};

describe("Zoiko staff page (team layout)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    svc.getStaffInviteConfig.mockResolvedValue(CONFIG);
    svc.listStaffInvites.mockResolvedValue({ invites: INVITES });
    svc.listPlatformUsers.mockResolvedValue({ users: USERS });
    svc.getApprovalReadiness.mockResolvedValue(READINESS);
    svc.listRoleChanges.mockResolvedValue({ changes: [] });
    run.mockImplementation((fn) => fn({ code: "123456" }));
  });
  afterEach(cleanup);

  it("header: title, one-line subtitle and the primary Invite staff button", async () => {
    mount();
    expect(screen.getByRole("heading", { name: "Zoiko staff" })).toBeInTheDocument();
    expect(screen.getByText("People who can manage the Zoiko Billing platform.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Invite staff" })).toBeInTheDocument();
  });

  it("who can approve: one compact line", async () => {
    mount();
    expect(await screen.findByTestId("approvers")).toHaveTextContent("✓ b@zoikogroup.com can approve your requests");
    expect(screen.getByTestId("self-approval")).not.toHaveAttribute("open");
  });

  it("the hint for a WITHDRAWN invite is hidden, and readiness is asked again after a withdraw", async () => {
    svc.getApprovalReadiness.mockResolvedValue({ ...READINESS, other_active_platform_admins: [], pending_invites: [
      { id: 13, name: "Wes Drawn", email: "wes@zoikogroup.com", gives_platform_administrator: true, status: "withdrawn" },
      { id: 11, name: "Bo Li", email: "bo@zoikogroup.com", gives_platform_administrator: true, status: "pending" },
    ] });
    mount();
    expect(await screen.findByText(/Bo Li \(bo@zoikogroup\.com\) can approve this once/)).toBeInTheDocument();
    expect(screen.queryByText(/Wes Drawn \(wes@zoikogroup\.com\) can approve/)).toBeNull();
    const calls = svc.getApprovalReadiness.mock.calls.length;
    svc.withdrawStaffInvite.mockResolvedValue({});
    svc.listStaffInvites.mockResolvedValue({ invites: INVITES.map((i) => (i.id === 11 ? { ...i, status: "withdrawn" } : i)) });
    fireEvent.click(screen.getByRole("button", { name: "Withdraw invitation for bo@zoikogroup.com" }));
    await waitFor(() => expect(screen.queryByText(/Bo Li \(bo@zoikogroup\.com\) can approve/)).toBeNull());     // gone without a page reload
    await waitFor(() => expect(svc.getApprovalReadiness.mock.calls.length).toBeGreaterThan(calls));   // re-asked after the reload
  });

  it("staff accounts come first: initials, name, email, role chips, status badge, last sign-in, You tag", async () => {
    mount();
    await screen.findByRole("table", { name: "Zoiko staff accounts" });
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings.indexOf("Staff accounts")).toBeLessThan(headings.indexOf("Invitations"));
    const mine = rowOf("me@zoikogroup.com");
    expect(within(mine).getByText("PA")).toBeInTheDocument();
    expect(within(mine).getByText("Pat Admin")).toBeInTheDocument();
    expect(within(mine).getByText("You")).toBeInTheDocument();
    expect(within(mine).getAllByText("2h ago").length).toBeGreaterThan(0);
    expect(within(mine).getAllByText(L.platform_administrator).length).toBeGreaterThan(0);
    expect(within(mine).getByText("Active")).toBeInTheDocument();
    const invited = rowOf("new@zoikogroup.com");
    expect(within(invited).getByText("Invited")).toBeInTheDocument();
    expect(within(invited).getAllByText("Never").length).toBeGreaterThan(0);
    expect(within(invited).queryByText("You")).toBeNull();
  });

  it("deactivated accounts sit in a collapsed 'Deactivated (n)' section", async () => {
    mount();
    await screen.findByRole("table", { name: "Zoiko staff accounts" });
    expect(within(accounts()).queryByText("gone@zoikogroup.com")).toBeNull();
    const section = screen.getByTestId("deactivated-staff");
    expect(section).not.toHaveAttribute("open");
    expect(within(section).getByText("Deactivated (1)")).toBeInTheDocument();
    expect(within(section).getByText("Deactivated", { selector: "span" })).toBeInTheDocument();
  });

  it("row menu: setup link and deactivate on others, never on your own row; Edit roles opens Platform Roles for that person", async () => {
    mount();
    await screen.findByRole("table", { name: "Zoiko staff accounts" });
    openMenu("me@zoikogroup.com");
    expect(screen.getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["Edit roles", "Set display name"]);
    fireEvent.keyDown(document, { key: "Escape" });
    openMenu("new@zoikogroup.com");
    expect(screen.getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["Copy password setup link", "Edit roles", "Set display name", "Deactivate"]);
    fireEvent.click(screen.getByRole("menuitem", { name: "Edit roles" }));
    expect(await screen.findByTestId("where")).toHaveTextContent("/super-admin/platform-roles?user=5");
  });

  it("Copy password setup link shows the link once with the private-sending warning", async () => {
    svc.createStaffSetupLink.mockResolvedValue({ link: "https://x.test/reset-password?token=abc", email: "new@zoikogroup.com", email_sent: true });
    mount();
    await screen.findByRole("table", { name: "Zoiko staff accounts" });
    openMenu("new@zoikogroup.com");
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy password setup link" }));
    expect(await screen.findByLabelText("Setup link")).toHaveValue("https://x.test/reset-password?token=abc");
    expect(svc.createStaffSetupLink).toHaveBeenCalledWith(5);
    expect(screen.getByTestId("setup-link-warning")).toHaveTextContent("Send this link privately (not in a group). It works once and expires in 24 hours.");
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByLabelText("Setup link")).toBeNull();
  });

  it("a refused setup link shows the server's plain reason and no dialog", async () => {
    svc.createStaffSetupLink.mockRejectedValue({ detail: "This account is deactivated. Reactivate it before creating a setup link." });
    mount();
    await screen.findByRole("table", { name: "Zoiko staff accounts" });
    openMenu("new@zoikogroup.com");
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy password setup link" }));
    expect(await screen.findByText(/This account is deactivated/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Setup link")).toBeNull();
  });

  it("deactivate: a reason of at least 10 characters, then the existing call; a server refusal stays in the dialog", async () => {
    svc.setStaffActive.mockRejectedValueOnce({ detail: "This is the last active tenant tax approver." }).mockResolvedValueOnce({});
    mount();
    await screen.findByRole("table", { name: "Zoiko staff accounts" });
    openMenu("new@zoikogroup.com");
    fireEvent.click(screen.getByRole("menuitem", { name: "Deactivate" }));
    const dialog = await screen.findByRole("dialog", { name: "Deactivate new@zoikogroup.com?" });
    const confirm = within(dialog).getByRole("button", { name: "Deactivate account" });
    expect(within(dialog).queryByTestId("reason-dialog-warning")).toBeNull();          // not an admin: no shortfall warning
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Too short" } });
    expect(confirm).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Left the company today" } });
    fireEvent.click(confirm);
    expect(await within(dialog).findByText("This is the last active tenant tax approver.")).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/Reason/)).toHaveValue("Left the company today");
    fireEvent.click(confirm);
    await waitFor(() => expect(svc.setStaffActive).toHaveBeenLastCalledWith(5, false, "Left the company today"));
    expect(await screen.findByText("Account deactivated.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Deactivate new@zoikogroup.com?" })).toBeNull();
  });

  it("deactivate warns when it would leave fewer than 2 active Platform Administrators", async () => {
    mount();
    await screen.findByRole("table", { name: "Zoiko staff accounts" });
    openMenu("b@zoikogroup.com");
    fireEvent.click(screen.getByRole("menuitem", { name: "Deactivate" }));
    const dialog = await screen.findByRole("dialog", { name: "Deactivate b@zoikogroup.com?" });
    expect(within(dialog).getByTestId("reason-dialog-warning")).toHaveTextContent("This would leave only 1 active Platform Administrator.");
  });

  it("invite panel: names, company email with the domain hint, roles grouped with one-line descriptions, approval note", async () => {
    const panel = await openPanel();
    expect(within(panel).getByText("Use a company address: @zoikogroup.com.")).toBeInTheDocument();
    for (const [group, roles] of [["Administration", ["platform_administrator"]],
      ["Operations", ["support_operator", "security_operator", "reliability_operator", "auditor", "finance_readonly"]],
      ["Tax", ["tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory"]]]) {
      const box = within(panel).getByRole("group", { name: group });
      expect(within(box).getAllByRole("checkbox").map((c) => c.closest("label").querySelector("span span").textContent)).toEqual(roles.map((r) => L[r]));
    }
    expect(within(panel).getByRole("checkbox", { name: L.tax_reviewer })).toHaveAccessibleDescription("Drafts tax registry changes. Cannot approve them.");
    expect(within(panel).getAllByText(/Another Platform Administrator must approve before the email is sent\./).length).toBeGreaterThan(0);
    expect(within(panel).getByText(/They approve with MFA, and the new person sets up MFA on first sign-in\./)).toBeInTheDocument();
    fireEvent.change(within(panel).getByLabelText("Company email"), { target: { value: "eve@gmail.com" } });
    expect(within(panel).getByText(/This domain is not on the allowed list/)).toBeInTheDocument();
  });

  it("the MFA words in the panel follow SUPER_ADMIN_MFA_REQUIRED", async () => {
    mfaFlags.staffRequired = false;
    const panel = await openPanel();
    expect(within(panel).queryByText(/approve with MFA/)).toBeNull();
    mfaFlags.staffRequired = true;
  });

  it("Tax Reviewer + Tax Publisher together: inline warning and the submit button is disabled", async () => {
    const panel = await openPanel();
    fireEvent.change(within(panel).getByLabelText(/Reason/), { target: { value: "Joins the tax team" } });
    fireEvent.click(within(panel).getByRole("checkbox", { name: L.tax_reviewer }));
    expect(within(panel).getByRole("button", { name: "Request invitation" })).toBeEnabled();
    fireEvent.click(within(panel).getByRole("checkbox", { name: L.tax_publisher }));
    expect(within(panel).getByTestId("role-conflict")).toHaveTextContent("Tax Reviewer and Tax Publisher can't be given to the same person.");
    expect(within(panel).getByRole("button", { name: "Request invitation" })).toBeDisabled();
    fireEvent.click(within(panel).getByRole("checkbox", { name: L.tax_publisher }));
    expect(within(panel).queryByTestId("role-conflict")).toBeNull();
  });

  it("requests an invitation, closes the panel and says who approves", async () => {
    svc.requestStaffInvite.mockResolvedValue({ id: 20 });
    const panel = await openPanel();
    fireEvent.change(within(panel).getByLabelText("First name"), { target: { value: "Cy" } });
    fireEvent.change(within(panel).getByLabelText("Last name"), { target: { value: "Dee" } });
    fireEvent.change(within(panel).getByLabelText("Company email"), { target: { value: " cy2@zoikogroup.com " } });
    fireEvent.click(within(panel).getByRole("checkbox", { name: L.auditor }));
    fireEvent.change(within(panel).getByLabelText(/Reason/), { target: { value: "Joins the audit team" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Request invitation" }));
    await waitFor(() => expect(svc.requestStaffInvite).toHaveBeenCalledWith({ first_name: "Cy", last_name: "Dee", email: "cy2@zoikogroup.com", roles: ["auditor"], reason: "Joins the audit team" }));
    expect(await screen.findByText(/Invitation requested\. Another Platform Administrator must approve it/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Invite staff" })).toBeNull();
  });

  it("an email that already belongs to a staff account is shown under the email field, and the form is kept", async () => {
    svc.requestStaffInvite.mockRejectedValue({ status: 409, code: "STAFF_EMAIL_EXISTS", message: "Something else" });
    const panel = await openPanel();
    fireEvent.change(within(panel).getByLabelText("First name"), { target: { value: "Cy" } });
    fireEvent.change(within(panel).getByLabelText("Last name"), { target: { value: "Dee" } });
    fireEvent.change(within(panel).getByLabelText("Company email"), { target: { value: "Cy@Zoikogroup.com" } });
    fireEvent.click(within(panel).getByRole("checkbox", { name: L.auditor }));
    fireEvent.change(within(panel).getByLabelText(/Reason/), { target: { value: "Joins the audit team" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Request invitation" }));
    expect(await within(panel).findByText("This email already belongs to a Zoiko staff account.")).toHaveAttribute("id", "staff-invite-email-error");
    expect(within(panel).getByLabelText("Company email")).toHaveAttribute("aria-invalid", "true");
    expect(within(panel).getByLabelText("Company email")).toHaveValue("Cy@Zoikogroup.com");
    expect(within(panel).getByLabelText("First name")).toHaveValue("Cy");
    fireEvent.change(within(panel).getByLabelText("Company email"), { target: { value: "cy3@zoikogroup.com" } });
    expect(within(panel).queryByText("This email already belongs to a Zoiko staff account.")).toBeNull();
  });

  it("Esc closes the invite panel", async () => {
    await openPanel();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Invite staff" })).toBeNull();
  });

  it("invitations: Pending tab offers Approve/Reject on someone else's request and Withdraw on your own", async () => {
    svc.approveStaffInvite.mockResolvedValue({ email_sent: true });
    mount();
    const tab = await screen.findByRole("tab", { name: "Pending (2)" });
    expect(tab).toHaveAttribute("aria-selected", "true");
    expect(screen.getAllByRole("button", { name: /^Approve invitation for/ })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Approve invitation for bo@zoikogroup.com" })).toBeNull();     // maker != checker
    expect(screen.getByRole("button", { name: "Withdraw invitation for bo@zoikogroup.com" })).toBeInTheDocument();
    expect(screen.getByText("Another administrator must approve.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve invitation for asha@zoikogroup.com" }));
    await waitFor(() => expect(svc.approveStaffInvite).toHaveBeenCalledWith(10, { code: "123456" }));
    expect(await screen.findByText(/invitation email was sent/)).toBeInTheDocument();
  });

  it("reject asks for a reason in a dialog, not a browser prompt", async () => {
    const prompt = vi.spyOn(window, "prompt");
    svc.rejectStaffInvite.mockResolvedValue({});
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Reject invitation for asha@zoikogroup.com" }));
    const dialog = await screen.findByRole("dialog", { name: "Reject the invitation for asha@zoikogroup.com?" });
    fireEvent.change(within(dialog).getByLabelText(/Why are you rejecting/), { target: { value: "Wrong team" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject invitation" }));
    await waitFor(() => expect(svc.rejectStaffInvite).toHaveBeenCalledWith(10, "Wrong team"));
    expect(prompt).not.toHaveBeenCalled();
  });

  it("Approved tab shows Copy invite link; Closed tab is collapsed by default", async () => {
    svc.copyStaffInviteLink.mockResolvedValue({ link: "https://x.test/accept-invite?token=zzz", email: "cy@zoikogroup.com" });
    mount();
    fireEvent.click(await screen.findByRole("tab", { name: "Approved (1)" }));
    fireEvent.click(screen.getByRole("button", { name: "Copy invite link for cy@zoikogroup.com" }));
    expect(await screen.findByLabelText("Link to send")).toHaveValue("https://x.test/accept-invite?token=zzz");
    expect(svc.copyStaffInviteLink).toHaveBeenCalledWith(12);
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    fireEvent.click(screen.getByRole("tab", { name: "Closed (2)" }));
    const closed = screen.getByTestId("closed-invites");
    expect(closed).not.toHaveAttribute("open");
    expect(within(closed).getByText("Show 2 withdrawn, rejected or expired invitations")).toBeInTheDocument();
    expect(within(closed).getByText("Withdrawn")).toBeInTheDocument();
  });

  it("owner bootstrap: only when the server says so, asks the question, needs a reason, then MFA", async () => {
    svc.getStaffInviteConfig.mockResolvedValue({ ...CONFIG, owner_bootstrap_available: true });
    svc.approveStaffInvite.mockResolvedValue({ email_sent: true });
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Approve it myself" }));
    const yes = screen.getByRole("button", { name: "Yes, approve it myself" });
    expect(yes).toBeDisabled();
    fireEvent.change(document.getElementById("owner-reason"), { target: { value: "Bootstrapping the first colleague" } });
    fireEvent.click(yes);
    await waitFor(() => expect(svc.approveStaffInvite).toHaveBeenCalledWith(11, { code: "123456", owner_self_approve: true, reason: "Bootstrapping the first colleague" }));
  });

  it("loading, empty and error states", async () => {
    let release;
    svc.listPlatformUsers.mockReturnValue(new Promise((r) => { release = r; }));
    mount();
    expect(screen.getAllByRole("status", { name: "Loading Zoiko staff" }).length).toBeGreaterThan(0);
    release({ users: [] });
    svc.listStaffInvites.mockResolvedValue({ invites: [] });
    expect(await screen.findByText("No staff accounts yet")).toBeInTheDocument();
    cleanup();
    svc.listPlatformUsers.mockResolvedValue({ users: USERS });
    svc.listStaffInvites.mockResolvedValue({ invites: [] });
    mount();
    expect(await screen.findByText("No invitations are waiting for approval.")).toBeInTheDocument();
    cleanup();
    svc.listStaffInvites.mockRejectedValue({ detail: "Server unavailable" });
    mount();
    expect(await screen.findByText(/Server unavailable/)).toBeInTheDocument();
  });

  it("a held role change shows Pending approval on the row; the menu reviews it and the other admin approves with MFA", async () => {
    svc.listRoleChanges.mockResolvedValue({ changes: [{
      id: 31, status: "pending", target_user_id: 5, target_email: "new@zoikogroup.com", grant_roles: ["tax_publisher"], gates: null,
      remove_on_approval: [], reason: "Month-end cover", requested_by: 6, requested_by_label: "Bea Admin (b@zoikogroup.com)",
      requested_at: "2026-12-24T09:00:00Z", approvers: [{ name: "Pat Admin", email: "me@zoikogroup.com" }],
      requested_by_you: false, for_you: false, you_can_decide: true }] });
    svc.approveRoleChange.mockResolvedValue({ message: "Approved: new@zoikogroup.com now holds auditor, tax_publisher." });
    mount();
    await screen.findByText("new@zoikogroup.com");
    expect(within(rowOf("new@zoikogroup.com")).getByTestId("staff-pending-approval")).toHaveTextContent("Pending approval");
    expect(within(rowOf("b@zoikogroup.com")).queryByTestId("staff-pending-approval")).toBeNull();
    openMenu("b@zoikogroup.com");
    expect(screen.queryByRole("menuitem", { name: "Review pending change" })).toBeNull();
    fireEvent.keyDown(document.activeElement || document.body, { key: "Escape" });
    openMenu("new@zoikogroup.com");
    fireEvent.click(screen.getByRole("menuitem", { name: "Review pending change" }));
    const dialog = await screen.findByRole("dialog", { name: /^Review pending change for / });
    expect(within(dialog).getByTestId("role-change-details")).toHaveTextContent("Tax Publisher");
    expect(within(dialog).getByText("Month-end cover")).toBeInTheDocument();
    expect(within(dialog).getByText("Pat Admin (me@zoikogroup.com) can approve.")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Approve change" }));
    await waitFor(() => expect(svc.approveRoleChange).toHaveBeenCalledWith(31, { code: "123456" }));
    expect(run).toHaveBeenCalled();                                                              // through the MFA step-up
    expect(await screen.findByText("Approved: new@zoikogroup.com now holds auditor, tax_publisher.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: /^Review pending change for / })).toBeNull();
  });

  it("only a platform administrator sees it", () => {
    current.user = { id: 1, role: "super_admin", platform_role: "auditor" };
    mount();
    expect(screen.getByRole("alert")).toHaveTextContent("Only a Platform Administrator");
    expect(svc.getStaffInviteConfig).not.toHaveBeenCalled();
    current.user = { id: 1, role: "super_admin", platform_role: "platform_administrator" };
  });

  it("has no axe violations (page, invite panel, deactivate dialog)", async () => {
    const { container } = mount();
    await screen.findByRole("table", { name: "Zoiko staff accounts" });
    expect(await axe(container)).toHaveNoViolations();
    await openPanel(true);
    expect(await axe(document.body)).toHaveNoViolations();
    fireEvent.keyDown(document, { key: "Escape" });
    openMenu("new@zoikogroup.com");
    fireEvent.click(screen.getByRole("menuitem", { name: "Deactivate" }));
    await screen.findByRole("dialog", { name: "Deactivate new@zoikogroup.com?" });
    expect(await axe(document.body)).toHaveNoViolations();
  });
});
