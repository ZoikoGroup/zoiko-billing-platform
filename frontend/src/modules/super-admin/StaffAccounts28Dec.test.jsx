import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "../../test/a11y";

/* Zoiko staff, 28 December 2026: items 52 (roles, cards), 53 (email first, display name) and 54 (password setup link). */

const { svc } = vi.hoisted(() => ({
  svc: Object.fromEntries(["getStaffInviteConfig", "listStaffInvites", "requestStaffInvite", "approveStaffInvite", "rejectStaffInvite", "withdrawStaffInvite",
    "createStaffSetupLink", "copyStaffInviteLink", "resendStaffInvite", "setStaffActive", "setStaffDisplayName", "listPlatformUsers", "getApprovalReadiness",
    "listRoleChanges", "approveRoleChange", "rejectRoleChange", "withdrawRoleChange"].map((n) => [n, vi.fn()])),
}));
vi.mock("../../api/client", async (o) => ({ ...(await o()), getStoredUser: () => ({ id: 1, role: "super_admin", platform_role: "platform_administrator" }) }));
vi.mock("../../service/staffInviteService", () => svc);
vi.mock("../../service/platformRoleService", () => ({
  listPlatformUsers: (...a) => svc.listPlatformUsers(...a), listRoleChanges: (...a) => svc.listRoleChanges(...a), approveRoleChange: vi.fn(), rejectRoleChange: vi.fn(),
  withdrawRoleChange: vi.fn(),
}));
vi.mock("../../service/mfaSettings", () => ({ useMfaSettings: () => ({ tenantEnabled: true, staffRequired: true, loaded: true }) }));
vi.mock("../tax-control-center/shared", () => ({ useStepUp: () => ({ run: vi.fn(), modal: null }) }));

import PlatformStaffPage from "./PlatformStaffPage";
import { isGenericName, orderRoles, passwordLinkLabel, staffIdentity } from "./staffPageText";

const user = (id, email, over = {}) => ({ id, email, first_name: "Platform", last_name: "Admin", role: "super_admin", is_active: true, password_state: "set",
  platform_roles: ["auditor"], last_login_at: null, ...over });
const FIVE = ["tenant_tax_approver", "auditor", "tax_reviewer", "platform_administrator", "support_operator"];
const mount = () => render(<MemoryRouter><PlatformStaffPage /></MemoryRouter>);
const row = async (id) => (await waitFor(() => { const r = document.querySelector(`[data-staff-row="${id}"]`); expect(r).toBeTruthy(); return r; }));
const chips = (el) => [...el.querySelectorAll("[data-role-chip]")].map((c) => c.dataset.roleChip);
const menuOf = async (email) => { fireEvent.click(await screen.findByRole("button", { name: `Actions for ${email}` })); return screen.getAllByRole("menuitem").map((m) => m.textContent); };

beforeEach(() => {
  vi.clearAllMocks();
  svc.getStaffInviteConfig.mockResolvedValue({ allowed_domains: ["zoiko.example"], roles: [], conflicts: [] });
  svc.listStaffInvites.mockResolvedValue({ invites: [] });
  svc.listRoleChanges.mockResolvedValue({ changes: [] });
  svc.getApprovalReadiness.mockResolvedValue({ checks: [], other_active_platform_admins: [], pending_invites: [] });
  svc.listPlatformUsers.mockResolvedValue({ users: [
    user(1, "me@zoiko.example", { first_name: "Pat", last_name: "Okoro" }),
    user(2, "ops@zoiko.example", { platform_roles: FIVE }),
    user(3, "tax@zoiko.example", { platform_roles: [...FIVE].reverse() }),
    user(4, "new@zoiko.example", { derived_status: "invited", password_state: "never_set" }),
    user(5, "reset@zoiko.example", { password_state: "reset_pending" }),
  ] });
});

describe("item 52: roles", () => {
  it("three chips and '+2 more', in the same order on every row whatever the grant order, grouped with titles", async () => {
    mount();
    const two = await row(2), three = await row(3);
    expect(chips(two)).toEqual(["platform_administrator", "support_operator", "auditor"]);
    expect(chips(three)).toEqual(chips(two));
    expect(within(two).getByText("Administration")).toBeInTheDocument();
    expect(within(two).queryByText("Tax")).toBeNull();
    const more = within(two).getByRole("button", { name: "+2 more roles of ops@zoiko.example" });
    expect(more).toHaveTextContent("+2 more");
    fireEvent.click(more);
    expect(chips(two)).toEqual(["platform_administrator", "support_operator", "auditor", "tax_reviewer", "tenant_tax_approver"]);
    expect(within(two).getByText("Tax")).toBeInTheDocument();
    fireEvent.click(within(two).getByRole("button", { name: /Show fewer roles/ }));
    expect(chips(two)).toHaveLength(3);
    expect(orderRoles(["tax_reviewer", "mystery", "auditor"])).toEqual(["auditor", "tax_reviewer", "mystery"]);
  });

  it("under 1024px: a card per person with the status and last sign-in, no table", async () => {
    const real = window.matchMedia;
    window.matchMedia = (query) => ({ matches: query.includes("1023.98px"), media: query, addEventListener() {}, removeEventListener() {} });
    try {
      const { container } = mount();
      const card = await row(2);
      expect(card.tagName).toBe("LI");
      expect(screen.queryByTestId("staff-table")).toBeNull();
      expect(within(card).getByText("Active")).toBeInTheDocument();
      expect(within(card).getByText("Last sign-in: Never")).toBeInTheDocument();
      expect((await axe(container)).violations).toEqual([]);
    } finally { window.matchMedia = real; }
  });
});

describe("item 53: who is who", () => {
  it("the email leads for a generic name, a real name leads otherwise", async () => {
    mount();
    expect((await row(2)).textContent).toMatch(/^P?A?.*ops@zoiko\.examplePlatform Admin/);
    expect((await row(1)).textContent).toMatch(/Pat Okoro.*me@zoiko\.example/);
    expect(staffIdentity({ email: "a@x.example", first_name: "Platform", last_name: "Admin" })).toEqual({ main: "a@x.example", sub: "Platform Admin" });
    expect(staffIdentity({ email: "a@x.example" })).toEqual({ main: "a@x.example", sub: null });
    expect(isGenericName(" platform  ADMIN ")).toBe(true);
    expect(isGenericName("Pat Admin")).toBe(false);
  });

  it("the deactivate dialog names the email in its title", async () => {
    mount();
    await menuOf("ops@zoiko.example");
    fireEvent.click(screen.getByRole("menuitem", { name: "Deactivate" }));
    expect(await screen.findByRole("dialog", { name: "Deactivate ops@zoiko.example?" })).toBeInTheDocument();
  });

  it("Set display name saves the names only and says the email stays", async () => {
    svc.setStaffDisplayName.mockResolvedValue({ id: 2 });
    mount();
    await menuOf("ops@zoiko.example");
    fireEvent.click(screen.getByRole("menuitem", { name: "Set display name" }));
    const dialog = await screen.findByRole("dialog", { name: "Set display name for ops@zoiko.example" });
    expect(dialog).toHaveTextContent("The email stays the same.");
    expect(within(dialog).getByRole("button", { name: "Save name" })).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText("First name"), { target: { value: "Omar" } });
    fireEvent.change(within(dialog).getByLabelText("Last name"), { target: { value: "Peters" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save name" }));
    await waitFor(() => expect(svc.setStaffDisplayName).toHaveBeenCalledWith(2, { first_name: "Omar", last_name: "Peters" }));
    expect(await screen.findByText("Display name saved.")).toBeInTheDocument();
  });
});

describe("item 54: the password setup link", () => {
  it("is not offered for an account that already signs in", async () => {
    mount();
    expect(await menuOf("ops@zoiko.example")).toEqual(["Edit roles", "Set display name", "Deactivate"]);
  });

  it("is offered when no password was ever set, and named as a reset when one is pending", async () => {
    mount();
    expect(await menuOf("new@zoiko.example")).toContain("Copy password setup link");
    fireEvent.keyDown(document.activeElement, { key: "Escape" });
    expect(await menuOf("reset@zoiko.example")).toContain("Copy a new password reset link");
    expect(passwordLinkLabel({ is_active: true })).toBeNull();
  });
});
