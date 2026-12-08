import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PLATFORM_ROLE_LABELS } from "../../config/roles";

const { current, svc } = vi.hoisted(() => ({
  current: { user: { id: 1, platform_role: "platform_administrator" } },
  svc: { listPlatformUsers: vi.fn(), getPlatformRole: vi.fn(), setPlatformRole: vi.fn() },
}));

vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("../../service/platformRoleService", () => ({
  listPlatformUsers: (...a) => svc.listPlatformUsers(...a),
  getPlatformRole: (...a) => svc.getPlatformRole(...a),
  setPlatformRole: (...a) => svc.setPlatformRole(...a),
}));

import PlatformRolesPage from "./PlatformRolesPage";

const users = [
  { id: 1, email: "admin@x.test", role: "super_admin", platform_role: "platform_administrator" },
  { id: 2, email: "sig@x.test", role: "super_admin", platform_role: "support_operator" },
  { id: 3, email: "org@x.test", role: "org_admin", platform_role: null },
];

beforeEach(() => {
  Object.values(svc).forEach((f) => f.mockReset());
  svc.listPlatformUsers.mockResolvedValue({ users });
  svc.getPlatformRole.mockResolvedValue({ gates: [], pending_tenant_proposals: 0, other_active_tenant_tax_approvers: 0 });
  svc.setPlatformRole.mockResolvedValue({ message: "Platform role for sig@x.test set." });
  current.user = { id: 1, platform_role: "platform_administrator" };
});
afterEach(cleanup);

const open = async (email = "sig@x.test") => {
  render(<MemoryRouter><PlatformRolesPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: `Change platform role for ${email}` }));
  await screen.findByRole("radio", { name: /Tenant Tax Approver/ });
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
      expect(screen.getByRole("radio", { name: (n) => n.startsWith(label) })).toBeInTheDocument();
    }
    expect(screen.getAllByRole("radio")).toHaveLength(Object.keys(PLATFORM_ROLE_LABELS).length);
    expect(screen.getByRole("radio", { name: /Release Signatory/ })).toHaveAccessibleName(/Signs the release gates/);
  });

  it("shows the G1-G8 checklist only for release_signatory and saves the ticked gates", async () => {
    await open();
    expect(screen.queryByLabelText(/^G1 /)).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: /Release Signatory/ }));
    for (const g of ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8"]) expect(screen.getByLabelText(new RegExp(`^${g} `))).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/^G2 /));
    fireEvent.click(screen.getByLabelText(/^G8 /));
    fireEvent.click(screen.getByRole("button", { name: "Save platform role" }));
    await waitFor(() => expect(svc.setPlatformRole).toHaveBeenCalledWith(2, "release_signatory", { gates: ["G2", "G8"], reason: undefined }));
  });

  it("asks for an MFA code when the backend requires step-up and retries once with it", async () => {
    const err = Object.assign(new Error("MFA step-up is required"), { code: "TAX_REGISTRY_STEP_UP_REQUIRED" });
    svc.setPlatformRole.mockRejectedValueOnce(err).mockResolvedValueOnce({ message: "ok" });
    await open();
    fireEvent.click(screen.getByRole("radio", { name: /Tenant Tax Approver/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform role" }));
    const user = userEvent.setup();
    const code = await screen.findByLabelText(/Authenticator code/);
    await user.type(code, "123456");
    await waitFor(() => expect(code).toHaveValue("123456"));
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(svc.setPlatformRole).toHaveBeenCalledTimes(2));
    expect(svc.setPlatformRole.mock.calls[1][2]).toMatchObject({ code: "123456" });
  });

  it("Cancel closes the editor without saving and returns focus to the row's button", async () => {
    await open();
    fireEvent.click(screen.getByRole("radio", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("heading", { name: /Platform role for sig@x.test/ })).toBeNull();
    expect(svc.setPlatformRole).not.toHaveBeenCalled();
    const rowButton = screen.getByRole("button", { name: "Change platform role for sig@x.test" });
    expect(rowButton).toBeEnabled();
    await waitFor(() => expect(rowButton).toHaveFocus());

    // Reopening starts from the saved role, not the discarded choice.
    fireEvent.click(rowButton);
    expect(await screen.findByRole("radio", { name: /Support Operator/ })).toBeChecked();
  });

  it("the close button and Escape also close the editor", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Close role editor" }));
    expect(screen.queryByRole("heading", { name: /Platform role for/ })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Change platform role for sig@x.test" }));
    const radio = await screen.findByRole("radio", { name: /Auditor/ });
    fireEvent.keyDown(radio, { key: "Escape" });
    expect(screen.queryByRole("heading", { name: /Platform role for/ })).toBeNull();
  });

  it("after a save the secondary button reads Close", async () => {
    await open();
    fireEvent.click(screen.getByRole("radio", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform role" }));
    expect(await screen.findByRole("button", { name: "Close" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });

  it("blocks assigning a tax role to yourself before calling the server", async () => {
    await open("admin@x.test");
    fireEvent.click(screen.getByRole("radio", { name: /Tenant Tax Approver/ }));
    expect(screen.getByRole("button", { name: "Save platform role" })).toBeDisabled();
    expect(screen.getByText(/cannot assign this role to yourself/)).toBeInTheDocument();
  });

  it("shows the backend's refusal (last approver) in an alert", async () => {
    svc.setPlatformRole.mockRejectedValueOnce(Object.assign(new Error("This is the last active tenant tax approver"), { code: "LAST_TENANT_TAX_APPROVER" }));
    await open();
    fireEvent.click(screen.getByRole("radio", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform role" }));
    expect(await screen.findByText(/last active tenant tax approver/)).toBeInTheDocument();
  });
});
