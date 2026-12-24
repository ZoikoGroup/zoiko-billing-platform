import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PLATFORM_ROLE_LABELS } from "../../config/roles";
import { axe } from "../../test/a11y";

const { current, svc } = vi.hoisted(() => ({
  current: { user: { id: 1, platform_role: "platform_administrator" } },
  svc: { listPlatformUsers: vi.fn(), getPlatformRole: vi.fn(), setPlatformRoles: vi.fn(), listRoleChanges: vi.fn(),
         approveRoleChange: vi.fn(), rejectRoleChange: vi.fn(), withdrawRoleChange: vi.fn() },
}));

vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("../../service/platformRoleService", () => ({
  listPlatformUsers: (...a) => svc.listPlatformUsers(...a),
  getPlatformRole: (...a) => svc.getPlatformRole(...a),
  setPlatformRoles: (...a) => svc.setPlatformRoles(...a),
  listRoleChanges: (...a) => svc.listRoleChanges(...a),
  approveRoleChange: (...a) => svc.approveRoleChange(...a),
  rejectRoleChange: (...a) => svc.rejectRoleChange(...a),
  withdrawRoleChange: (...a) => svc.withdrawRoleChange(...a),
}));

import PlatformRolesPage from "./PlatformRolesPage";

const users = [
  { id: 1, email: "admin@x.test", role: "super_admin", platform_role: "platform_administrator" },
  { id: 2, email: "sig@x.test", role: "super_admin", platform_role: "support_operator", platform_roles: ["support_operator"] },
  { id: 4, email: "multi@x.test", role: "super_admin", platform_role: "auditor", platform_roles: ["auditor", "tax_reviewer"] },
  { id: 3, email: "org@x.test", role: "org_admin", platform_role: null },
];

beforeEach(() => {
  Object.values(svc).forEach((f) => f.mockReset());
  svc.listPlatformUsers.mockResolvedValue({ users });
  svc.getPlatformRole.mockResolvedValue({ gates: [], pending_tenant_proposals: 0, other_active_tenant_tax_approvers: 0 });
  svc.setPlatformRoles.mockResolvedValue({ message: "Platform roles for sig@x.test set." });
  svc.listRoleChanges.mockResolvedValue({ changes: [] });
  current.user = { id: 1, platform_role: "platform_administrator" };
});
afterEach(cleanup);

const open = async (email = "sig@x.test") => {
  render(<MemoryRouter><PlatformRolesPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: `Change platform role for ${email}` }));
  await screen.findByRole("checkbox", { name: /Tenant Tax Approver/ });
};

describe("PlatformRolesPage (R2-1)", () => {
  it.each(["support_operator", "tax_publisher", "tenant_tax_approver", "release_signatory", "auditor", null])(
    "shows no access to %s and loads nothing", (role) => {
      current.user = { id: 9, platform_role: role };
      render(<MemoryRouter><PlatformRolesPage /></MemoryRouter>);
      expect(screen.getByRole("alert")).toHaveTextContent("No access to Platform Roles");
      expect(svc.listPlatformUsers).not.toHaveBeenCalled();
    });

  it("lists only Super Admin accounts and every platform role with a description", async () => {
    await open();
    expect(screen.queryByText("org@x.test")).toBeNull();
    for (const label of Object.values(PLATFORM_ROLE_LABELS)) {
      expect(screen.getByRole("checkbox", { name: (n) => n.startsWith(label) })).toBeInTheDocument();
    }
    expect(screen.getAllByRole("checkbox")).toHaveLength(Object.keys(PLATFORM_ROLE_LABELS).length);
    expect(screen.getByRole("checkbox", { name: /Release Signatory/ })).toHaveAccessibleName(/Signs the release gates/);
  });

  it("?user=<id> (Zoiko staff's Edit roles) opens that person's editor straight away; an unknown id opens nothing", async () => {
    render(<MemoryRouter initialEntries={["/super-admin/platform-roles?user=4"]}><PlatformRolesPage /></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "Platform roles for multi@x.test" })).toBeInTheDocument();
    cleanup();
    render(<MemoryRouter initialEntries={["/super-admin/platform-roles?user=99"]}><PlatformRolesPage /></MemoryRouter>);
    await screen.findByText("sig@x.test");
    expect(screen.queryByRole("heading", { name: /^Platform roles for / })).toBeNull();
  });

  it("shows every role a user holds in the list and ticks them in the editor", async () => {
    render(<MemoryRouter><PlatformRolesPage /></MemoryRouter>);
    expect(await screen.findByText("Auditor, Tax Reviewer")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Change platform role for multi@x.test" }));
    expect(await screen.findByRole("checkbox", { name: (n) => n.startsWith("Tax Reviewer") })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Auditor/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Support Operator/ })).not.toBeChecked();
  });

  it("saves several roles in one call (the existing one stays ticked)", async () => {
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Finance \(Read-Only\)/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    await waitFor(() => expect(svc.setPlatformRoles).toHaveBeenCalledWith(2, ["support_operator", "auditor", "finance_readonly"], { reason: undefined }));
  });

  it("turns off the role that conflicts with a ticked one and explains why", async () => {
    await open();
    const publisher = screen.getByRole("checkbox", { name: /Tax Publisher/ });
    fireEvent.click(screen.getByRole("checkbox", { name: (n) => n.startsWith("Tax Reviewer") }));
    expect(publisher).toBeDisabled();
    expect(screen.getByText(/Not available with Tax Reviewer\. A tax reviewer proposes rates/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: (n) => n.startsWith("Tax Reviewer") }));       // untick: the conflict goes away
    expect(publisher).toBeEnabled();
  });

  it("shows the server's role-conflict refusal in an alert", async () => {
    svc.setPlatformRoles.mockRejectedValueOnce(Object.assign(new Error("These platform roles cannot be held by the same user."), { code: "ROLE_CONFLICT" }));
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    expect(await screen.findByText(/cannot be held by the same user/)).toBeInTheDocument();
  });

  it("shows the G1-G8 checklist only for release_signatory and saves the ticked gates", async () => {
    await open();
    expect(screen.queryByLabelText(/^G1 /)).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: /Release Signatory/ }));
    for (const g of ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8"]) expect(screen.getByLabelText(new RegExp(`^${g} `))).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/^G2 /));
    fireEvent.click(screen.getByLabelText(/^G8 /));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    await waitFor(() => expect(svc.setPlatformRoles).toHaveBeenCalledWith(2, ["support_operator", "release_signatory"], { gates: ["G2", "G8"], reason: undefined }));
  });

  it("asks for an MFA code when the backend requires step-up and retries once with it", async () => {
    const err = Object.assign(new Error("MFA step-up is required"), { code: "TAX_REGISTRY_STEP_UP_REQUIRED" });
    svc.setPlatformRoles.mockRejectedValueOnce(err).mockResolvedValueOnce({ message: "ok" });
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Tenant Tax Approver/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    const user = userEvent.setup();
    const code = await screen.findByLabelText(/Authenticator code/);
    await user.type(code, "123456");
    await waitFor(() => expect(code).toHaveValue("123456"));
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(svc.setPlatformRoles).toHaveBeenCalledTimes(2));
    expect(svc.setPlatformRoles.mock.calls[1][2]).toMatchObject({ code: "123456" });
    expect(svc.setPlatformRoles.mock.calls[1][1]).toEqual(["support_operator", "tenant_tax_approver"]);
  });

  it("Cancel closes the editor without saving and returns focus to the row's button", async () => {
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("heading", { name: /Platform roles for sig@x.test/ })).toBeNull();
    expect(svc.setPlatformRoles).not.toHaveBeenCalled();
    const rowButton = screen.getByRole("button", { name: "Change platform role for sig@x.test" });
    expect(rowButton).toBeEnabled();
    await waitFor(() => expect(rowButton).toHaveFocus());

    // Reopening starts from the saved roles, not the discarded choice.
    fireEvent.click(rowButton);
    expect(await screen.findByRole("checkbox", { name: /Support Operator/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Auditor/ })).not.toBeChecked();
  });

  it("the close button and Escape also close the editor", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Close role editor" }));
    expect(screen.queryByRole("heading", { name: /Platform roles for/ })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Change platform role for sig@x.test" }));
    const radio = await screen.findByRole("checkbox", { name: /Auditor/ });
    fireEvent.keyDown(radio, { key: "Escape" });
    expect(screen.queryByRole("heading", { name: /Platform roles for/ })).toBeNull();
  });

  it("after a save the editor closes, a toast confirms, the row shows the new roles at once and gets focus", async () => {
    let reread;
    await open();
    svc.listPlatformUsers.mockReturnValueOnce(new Promise((res) => { reread = res; }));      // the quiet re-read is still running
    fireEvent.click(screen.getByRole("checkbox", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    expect(await screen.findByTestId("roles-toast")).toHaveTextContent("Roles saved for sig@x.test");
    expect(screen.queryByRole("heading", { name: /Platform roles for/ })).toBeNull();            // editor closed
    expect(screen.queryByText("Editing")).toBeNull();
    const row = document.querySelector('[data-role-row="2"]');
    expect(row).toHaveTextContent("Support Operator, Auditor");                                  // refreshed before the re-read returns
    expect(row).toHaveAttribute("data-just-saved", "true");
    expect(screen.queryByRole("status", { name: /Loading/ })).toBeNull();                       // the table is not swapped for a spinner
    const rowButton = screen.getByRole("button", { name: "Change platform role for sig@x.test" });
    expect(rowButton).toBeEnabled();
    await waitFor(() => expect(rowButton).toHaveFocus());
    reread({ users: users.map((u) => (u.id === 2 ? { ...u, platform_roles: ["support_operator", "auditor"] } : u)) });
    await waitFor(() => expect(svc.listPlatformUsers).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole("button", { name: "Dismiss message" }));
    expect(screen.queryByTestId("roles-toast")).toBeNull();
  });

  it("while saving every control is disabled, the button reads Saving… and a second click sends nothing", async () => {
    let finish;
    svc.setPlatformRoles.mockReturnValueOnce(new Promise((res) => { finish = res; }));
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Release Signatory/ }));
    fireEvent.click(screen.getByLabelText(/^G1 /));
    const save = screen.getByRole("button", { name: "Save platform roles" });
    fireEvent.click(save);
    const busy = await screen.findByRole("button", { name: "Saving…" });
    expect(busy).toBeDisabled();
    expect(screen.getByTestId("role-editor-form")).toBeDisabled();
    for (const box of screen.getAllByRole("checkbox")) expect(box).toBeDisabled();             // roles and gates
    expect(screen.getByLabelText("Reason (kept in the audit log)")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Close role editor" })).toBeDisabled();
    fireEvent.click(busy);
    fireEvent.click(busy);
    expect(svc.setPlatformRoles).toHaveBeenCalledTimes(1);
    finish({ message: "ok" });
    expect(await screen.findByTestId("roles-toast")).toHaveTextContent("Roles saved for sig@x.test");
    expect(svc.setPlatformRoles).toHaveBeenCalledTimes(1);
  });

  it("on an error the editor stays open with the server's message and nothing else changes", async () => {
    svc.setPlatformRoles.mockRejectedValueOnce(Object.assign(new Error("Only one save at a time."), { code: "CONFLICT" }));
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Only one save at a time.");
    expect(screen.getByRole("heading", { name: "Platform roles for sig@x.test" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Auditor/ })).toBeChecked();                     // the choice is kept
    expect(screen.getByRole("checkbox", { name: /Auditor/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Save platform roles" })).toBeEnabled();          // can try again
    expect(document.querySelector('[data-role-row="2"]')).toHaveTextContent("Support Operator");
    expect(document.querySelector('[data-role-row="2"]')).not.toHaveTextContent("Auditor");
    expect(screen.queryByTestId("roles-toast")).toBeNull();
    expect(svc.listPlatformUsers).toHaveBeenCalledTimes(1);                                      // no re-read
  });

  it("cancelling the MFA prompt keeps the editor open and shows no toast", async () => {
    svc.setPlatformRoles.mockRejectedValueOnce(Object.assign(new Error("MFA step-up is required"), { code: "TAX_REGISTRY_STEP_UP_REQUIRED" }));
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Tenant Tax Approver/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    const code = await screen.findByLabelText(/Authenticator code/);
    fireEvent.click(within(code.closest("[role=dialog]")).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Save platform roles" })).toBeEnabled());
    expect(screen.getByRole("heading", { name: "Platform roles for sig@x.test" })).toBeInTheDocument();
    expect(screen.queryByTestId("roles-toast")).toBeNull();
  });

  it("does not offer a tax, security or administrator role you do not hold to yourself", async () => {
    await open("admin@x.test");
    for (const name of [/Tenant Tax Approver/, /Tax Reviewer/, /Tax Publisher/, /Release Signatory/, /Security Operator/]) {
      const box = screen.getByRole("checkbox", { name });
      expect(box).toBeDisabled();
      expect(box, String(name)).not.toBeChecked();
    }
    expect(screen.getAllByText(/cannot give yourself this role/).length).toBeGreaterThan(0);
    expect(screen.getByRole("checkbox", { name: /Auditor/ })).not.toBeDisabled();            // a plain role is still offered
    expect(screen.getByRole("button", { name: "Save platform roles" })).toBeDisabled();       // nothing changed, nothing to save
  });

  it("owner bootstrap: the owner may give themselves a non-tax role after the question, never a tax role", async () => {
    svc.getPlatformRole.mockResolvedValue({ gates: [], pending_tenant_proposals: 0, other_active_tenant_tax_approvers: 0, owner_bootstrap_available: true });
    await open("admin@x.test");
    await waitFor(() => expect(screen.getByRole("checkbox", { name: /Security Operator/ })).not.toBeDisabled());
    expect(screen.getByRole("checkbox", { name: /Tax Reviewer/ })).toBeDisabled();             // tax roles stay locked for the owner too
    expect(screen.getByRole("checkbox", { name: /Release Signatory/ })).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /Security Operator/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    expect(screen.getByTestId("owner-self-approval-question")).toHaveTextContent("You are the only Platform Administrator. Approve this yourself?");
    expect(svc.setPlatformRoles).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText(/Reason \(kept in the audit log\)/, { selector: "#owner-reason" }), { target: { value: "Covering security for now" } });
    fireEvent.click(screen.getByRole("button", { name: "Yes, approve it myself" }));
    await waitFor(() => expect(svc.setPlatformRoles).toHaveBeenCalled());
    const [id, roles, body] = svc.setPlatformRoles.mock.calls[0];
    expect(id).toBe(1);
    expect(roles).toEqual(expect.arrayContaining(["platform_administrator", "security_operator"]));
    expect(body).toMatchObject({ owner_self_approve: true, reason: "Covering security for now" });
  });

  it("without the owner flag the same role stays locked for yourself", async () => {
    await open("admin@x.test");
    expect(screen.getByRole("checkbox", { name: /Security Operator/ })).toBeDisabled();
  });

  it("offers the same roles for another person", async () => {
    await open("sig@x.test");
    expect(screen.getByRole("checkbox", { name: /Tax Reviewer/ })).not.toBeDisabled();
  });

  it("shows the backend's refusal (last approver) in an alert", async () => {
    svc.setPlatformRoles.mockRejectedValueOnce(Object.assign(new Error("This is the last active tenant tax approver"), { code: "LAST_TENANT_TAX_APPROVER" }));
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    expect(await screen.findByText(/last active tenant tax approver/)).toBeInTheDocument();
  });
});

const HELD = {
  id: 9, status: "pending", target_user_id: 2, target_email: "sig@x.test", grant_roles: ["tax_publisher"], gates: null,
  remove_on_approval: [], reason: "Month-end cover", requested_by: 4, requested_by_label: "Multi (multi@x.test)",
  requested_at: "2026-12-24T09:00:00Z", approvers: [{ name: "Ben Staff", email: "ben@x.test" }],
  requested_by_you: false, for_you: false, you_can_decide: true,
};
const row = (id) => document.querySelector(`[data-role-row="${id}"]`);

describe("held role changes (24 Dec 2026)", () => {
  it("granting a sensitive role says it needs approval, then the toast names who can approve and the row shows Pending approval", async () => {
    svc.setPlatformRoles.mockResolvedValueOnce({ message: "Change sent for approval", applied: false, platform_roles: ["support_operator"],
      pending: { ...HELD, requested_by: 1, requested_by_you: true, you_can_decide: false }, held_roles: ["tax_publisher"] });
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Tax Publisher/ }));
    expect(screen.getByTestId("needs-approval-note")).toHaveTextContent("Adding Tax Publisher needs approval by another Platform Administrator.");
    svc.listRoleChanges.mockResolvedValue({ changes: [HELD] });                                   // what the quiet re-read returns after the save
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    expect(await screen.findByTestId("roles-toast")).toHaveTextContent("Change sent for approval — Ben Staff (ben@x.test) can approve");
    expect(screen.queryByRole("heading", { name: /Platform roles for/ })).toBeNull();
    expect(row(2)).toHaveTextContent("Support Operator");
    expect(row(2)).not.toHaveTextContent("Tax Publisher,");
    expect(within(row(2)).getByTestId("pending-approval")).toHaveTextContent("Pending approval");
    expect(within(row(2)).getByTestId("pending-approval")).toHaveTextContent("Adds Tax Publisher · Ben Staff (ben@x.test) can approve");
  });

  it("a plain grant needs no approval note and the toast just says saved", async () => {
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Auditor/ }));
    expect(screen.queryByTestId("needs-approval-note")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    expect(await screen.findByTestId("roles-toast")).toHaveTextContent(/^Roles saved for sig@x\.test$/);
  });

  it("a mixed save: the plain part is saved now and the sensitive part is sent for approval (and the toast says so)", async () => {
    svc.setPlatformRoles.mockResolvedValueOnce({ applied: true, platform_roles: ["auditor", "support_operator"], held_roles: ["tax_publisher"],
      pending: { ...HELD, requested_by: 1, requested_by_you: true, you_can_decide: false }, message: "saved" });
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Tax Publisher/ }));
    svc.listRoleChanges.mockResolvedValue({ changes: [HELD] });
    svc.listPlatformUsers.mockResolvedValue({ users: users.map((u) => (u.id === 2 ? { ...u, platform_roles: ["support_operator", "auditor"] } : u)) });
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    expect(await screen.findByTestId("roles-toast"))
      .toHaveTextContent("Roles saved for sig@x.test. Tax Publisher sent for approval — Ben Staff (ben@x.test) can approve");
    expect(row(2)).toHaveTextContent("Auditor");
    expect(within(row(2)).getByTestId("pending-approval")).toBeInTheDocument();
  });

  it("the other admin reviews it: Reject needs a reason of 5 characters, Approve goes through MFA and clears the badge", async () => {
    svc.listRoleChanges.mockResolvedValue({ changes: [HELD] });
    svc.rejectRoleChange.mockRejectedValueOnce(new Error("Give a reason (at least 5 characters) for rejecting the change."));
    svc.approveRoleChange.mockResolvedValueOnce({ message: "Approved: sig@x.test now holds support_operator, tax_publisher." });
    render(<MemoryRouter><PlatformRolesPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Review pending change for sig@x.test" }));
    let dialog = await screen.findByRole("dialog", { name: "Review pending change" });
    expect(within(dialog).getByText("Month-end cover")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject" }));
    const why = within(dialog).getByLabelText(/Why are you rejecting it/);
    fireEvent.change(why, { target: { value: "no" } });
    expect(within(dialog).getByRole("button", { name: "Reject change" })).toBeDisabled();
    fireEvent.change(why, { target: { value: "Needs finance sign-off" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject change" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("at least 5 characters");               // the server's refusal stays in the dialog
    expect(svc.rejectRoleChange).toHaveBeenCalledWith(9, "Needs finance sign-off");
    fireEvent.click(within(dialog).getByRole("button", { name: "Back" }));
    svc.listRoleChanges.mockResolvedValue({ changes: [] });
    fireEvent.click(within(dialog).getByRole("button", { name: "Approve change" }));
    await waitFor(() => expect(svc.approveRoleChange).toHaveBeenCalledWith(9, {}));
    expect(await screen.findByTestId("roles-toast")).toHaveTextContent("Approved: sig@x.test now holds support_operator, tax_publisher.");
    expect(screen.queryByRole("dialog", { name: "Review pending change" })).toBeNull();
    await waitFor(() => expect(within(row(2)).queryByTestId("pending-approval")).toBeNull());
  });

  it("the proposer can only withdraw; the person who gets the roles cannot decide", async () => {
    svc.listRoleChanges.mockResolvedValue({ changes: [{ ...HELD, requested_by_you: true, you_can_decide: false }] });
    svc.withdrawRoleChange.mockResolvedValueOnce({ message: "Withdrew the role change for sig@x.test." });
    render(<MemoryRouter><PlatformRolesPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Review pending change for sig@x.test" }));
    let dialog = await screen.findByRole("dialog", { name: "Review pending change" });
    expect(within(dialog).queryByRole("button", { name: "Approve change" })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Reject" })).toBeNull();
    expect(within(dialog).getByText(/You proposed this change/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Withdraw change" }));
    await waitFor(() => expect(svc.withdrawRoleChange).toHaveBeenCalledWith(9));
    expect(await screen.findByTestId("roles-toast")).toHaveTextContent("Withdrew the role change for sig@x.test.");
    cleanup();

    svc.listRoleChanges.mockResolvedValue({ changes: [{ ...HELD, for_you: true, you_can_decide: false }] });
    render(<MemoryRouter><PlatformRolesPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Review pending change for sig@x.test" }));
    dialog = await screen.findByRole("dialog", { name: "Review pending change" });
    expect(within(dialog).getByText(/gives roles to you/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Approve change" })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Withdraw change" })).toBeNull();
  });

  it("the review dialog has no axe violations", async () => {
    svc.listRoleChanges.mockResolvedValue({ changes: [HELD] });
    render(<MemoryRouter><PlatformRolesPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Review pending change for sig@x.test" }));
    await screen.findByRole("dialog", { name: "Review pending change" });
    expect(await axe(document.body)).toHaveNoViolations();
  });

  it("the editor says when a change for this person is already waiting", async () => {
    svc.getPlatformRole.mockResolvedValue({ gates: [], pending_tenant_proposals: 0, other_active_tenant_tax_approvers: 0, pending_change: HELD });
    await open();
    expect(await screen.findByTestId("editor-pending-change")).toHaveTextContent("Waiting for approval: Adds Tax Publisher. Ben Staff (ben@x.test) can approve.");
  });
});

describe("names with emails (24 Dec 2026)", () => {
  it("shows the email under a staff member's name, and the email alone when there is no name", async () => {
    svc.listPlatformUsers.mockResolvedValue({ users: [
      { id: 2, email: "sig@x.test", first_name: "Sig", last_name: "Nal", role: "super_admin", platform_role: "support_operator" },
      { id: 5, email: "noname@x.test", role: "super_admin", platform_role: "auditor" },
    ] });
    render(<MemoryRouter><PlatformRolesPage /></MemoryRouter>);
    expect(await screen.findByText("Sig Nal")).toBeInTheDocument();
    const emails = screen.getAllByTestId("role-row-email");
    expect(emails).toHaveLength(1);
    expect(emails[0]).toHaveTextContent("sig@x.test");
    expect(screen.getByText("noname@x.test")).toBeInTheDocument();
  });
});
