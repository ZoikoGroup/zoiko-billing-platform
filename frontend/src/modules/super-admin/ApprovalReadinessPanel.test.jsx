import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { get, failing } = vi.hoisted(() => ({ get: vi.fn(), failing: { on: false } }));
// A plain wrapper for the failing case: the vi.fn result tracker would report the rejection as unhandled.
vi.mock("../../service/staffInviteService", () => ({ getApprovalReadiness: () => (failing.on ? Promise.reject(new Error("boom")) : get()) }));

import ApprovalReadinessPanel from "./ApprovalReadinessPanel";

const base = {
  owner_email_configured: true, you_are_owner: true, active_platform_admins_count: 1, other_active_platform_admins: [],
  mfa_enrolled: true, bootstrap_applies: true, can_approve_own_items: true, pending_invites: [],
  checks: [
    { key: "owner_email_configured", ok: true, message: "Owner approval is switched on." },
    { key: "you_are_owner", ok: true, message: "You are the configured owner." },
    { key: "only_platform_administrator", ok: true, message: "You are the only active Platform Administrator." },
    { key: "mfa_enrolled", ok: true, message: "MFA is set up." },
  ],
};
const withFail = (key, message, extra = {}) => ({ ...base, can_approve_own_items: false, bootstrap_applies: false, ...extra,
  checks: base.checks.map((c) => (c.key === key ? { ...c, ok: false, message } : c)) });
const show = () => render(<MemoryRouter><ApprovalReadinessPanel /></MemoryRouter>);
const line = async (key) => screen.findByTestId(`readiness-${key}`);

beforeEach(() => { get.mockReset(); failing.on = false; });
afterEach(cleanup);

describe("Why can't I approve?", () => {
  it("everything passes: shows the existing confirmation wording", async () => {
    get.mockResolvedValue(base); show();
    expect(await screen.findByText("You can approve your own items")).toBeInTheDocument();
    expect(screen.getByText(/You are the only Platform Administrator\. Approve this yourself\?/)).toBeInTheDocument();
    for (const k of ["owner_email_configured", "you_are_owner", "only_platform_administrator", "mfa_enrolled"]) expect((await line(k)).dataset.ok).toBe("true");
  });

  it("setting not configured: cross plus the server-admin fix", async () => {
    get.mockResolvedValue(withFail("owner_email_configured", "Owner approval is off: the server setting PLATFORM_OWNER_EMAIL isn't set."));
    show();
    const l = await line("owner_email_configured");
    expect(l.dataset.ok).toBe("false");
    expect(l).toHaveTextContent("PLATFORM_OWNER_EMAIL isn't set");
    expect(screen.getByRole("heading", { name: "Why can't I approve?" })).toBeInTheDocument();
  });

  it("not the owner account", async () => {
    get.mockResolvedValue(withFail("you_are_owner", "You are not the configured owner."));
    show();
    expect(await line("you_are_owner")).toHaveTextContent("Sign in to the owner's Zoiko staff account");
  });

  it("another active Platform Administrator: names them and says how to fix", async () => {
    get.mockResolvedValue(withFail("only_platform_administrator", "Another active Platform Administrator exists (colleague@example.test). Deactivate it, or ask them to approve.", { other_active_platform_admins: [{ name: "A", email: "colleague@example.test" }] }));
    show();
    const l = await line("only_platform_administrator");
    expect(l).toHaveTextContent("colleague@example.test");
    expect(l).toHaveTextContent("Deactivate it, or ask them to approve");
  });

  it("no MFA: 'Set up MFA first' with a link", async () => {
    get.mockResolvedValue(withFail("mfa_enrolled", "Set up MFA first: approvals need a fresh authenticator code."));
    show();
    const l = await line("mfa_enrolled");
    expect(l).toHaveTextContent("Set up MFA first");
    expect(screen.getByRole("link", { name: "Set up MFA" })).toHaveAttribute("href", "/auth/mfa-required");
  });

  it("a pending Platform Administrator invite: says they can approve once accepted", async () => {
    get.mockResolvedValue(withFail("only_platform_administrator", "x", { pending_invites: [{ id: 1, name: "Rugvedh", email: "r@example.test", gives_platform_administrator: true }] }));
    show();
    expect(await screen.findByText("Rugvedh (r@example.test) can approve this once their invite is accepted and they have Platform Administrator.")).toBeInTheDocument();
  });

  it("SUPER_ADMIN_MFA_REQUIRED=false: MFA shows as Off (server setting), not a blocker, and no MFA setup link", async () => {
    get.mockResolvedValue({ ...base, mfa_off_by_setting: true, checks: base.checks.map((c) => (c.key === "mfa_enrolled" ? { ...c, ok: true, off_by_setting: true, message: "Off (server setting)." } : c)) });
    show();
    const l = await line("mfa_enrolled");
    expect(l).toHaveTextContent("Off (server setting).");
    expect(l.dataset.ok).toBe("true");
    expect(l).toHaveTextContent("Switched off by a server setting");
    expect(screen.queryByRole("link", { name: "Set up MFA" })).toBeNull();
    expect(screen.getByText("You can approve your own items")).toBeInTheDocument();
  });

  it("a failed request is a quiet note, not a crash", async () => {
    failing.on = true; show();
    expect(await screen.findByText(/Could not check approval readiness/)).toBeInTheDocument();
  });

  it("leads with the answer: another active administrator can approve; the owner checks sit in a collapsed section", async () => {
    get.mockResolvedValue(withFail("only_platform_administrator", "Another active Platform Administrator exists (colleague@example.test).", { other_active_platform_admins: [{ name: "A", email: "colleague@example.test" }] }));
    show();
    expect(await screen.findByTestId("approvers")).toHaveTextContent("colleague@example.test can approve this.");
    expect(screen.getByRole("heading", { name: "Who can approve" })).toBeInTheDocument();
    const section = screen.getByTestId("self-approval");
    expect(section.tagName).toBe("DETAILS");
    expect(section.open).toBe(false);
    expect(section).toHaveTextContent("Self-approval (owner route)");
  });

  it("nobody else can approve: the self-approval checks are open because they are the answer", async () => {
    get.mockResolvedValue(withFail("you_are_owner", "You are not the configured owner."));
    show();
    await line("you_are_owner");
    expect(screen.getByTestId("self-approval").open).toBe(true);
  });

  it("says 'owner approval is off' once, not twice", async () => {
    get.mockResolvedValue({ ...base, owner_email_configured: false, can_approve_own_items: false, bootstrap_applies: false, checks: [
      { key: "owner_email_configured", ok: false, message: "Owner approval is off: the server setting PLATFORM_OWNER_EMAIL isn't set." },
      { key: "you_are_owner", ok: false, message: "Owner approval is off, so nobody is the owner yet." },
      { key: "only_platform_administrator", ok: true, message: "x" }, { key: "mfa_enrolled", ok: true, message: "MFA is set up." }] });
    show();
    await line("owner_email_configured");
    expect(screen.queryByTestId("readiness-you_are_owner")).toBeNull();
    expect(screen.getAllByText(/Owner approval is off/)).toHaveLength(1);
  });

  it("hides the 'can approve once the invite is accepted' hint for a cancelled, rejected or expired invite", async () => {
    const inv = (id, extra) => ({ id, name: `P${id}`, email: `p${id}@example.test`, gives_platform_administrator: true, ...extra });
    get.mockResolvedValue(withFail("only_platform_administrator", "x", { pending_invites: [inv(1, { status: "pending" }), inv(2, { status: "withdrawn" }), inv(3, { status: "rejected" }), inv(4, { status: "pending", expired: true })] }));
    show();
    expect(await screen.findByText(/P1 \(.+\) can approve this once/)).toBeInTheDocument();
    for (const n of [2, 3, 4]) expect(screen.queryByText(new RegExp(`P${n} \\(p${n}@example\\.test\\) can approve`))).toBeNull();
  });

  it("a WITHDRAWN invite never shows the hint, also when the page's fresher list says it was withdrawn a moment ago", async () => {
    const inv = (id, extra) => ({ id, name: `W${id}`, email: `w${id}@example.test`, gives_platform_administrator: true, ...extra });
    get.mockResolvedValue(withFail("only_platform_administrator", "x", { pending_invites: [inv(1, { status: "withdrawn" }), inv(2, { status: "pending" }), inv(3, { status: "cancelled" })] }));
    render(<MemoryRouter><ApprovalReadinessPanel invites={[{ id: 2, status: "withdrawn" }]} /></MemoryRouter>);
    await screen.findByText("Why can't I approve?");
    expect(screen.queryByText(/W1 can approve/)).toBeNull();          // withdrawn on the server
    expect(screen.queryByText(/W2 can approve/)).toBeNull();          // stale answer, but the page knows it was withdrawn
    expect(screen.queryByText(/W3 can approve/)).toBeNull();          // cancelled
    expect(screen.queryByTestId("pending-hints")).toBeNull();
  });

  it("asks again when refreshKey changes, so a withdraw clears the hint without a reload", async () => {
    const pending = { id: 9, name: "Rae", email: "rae@example.test", gives_platform_administrator: true, status: "pending" };
    get.mockResolvedValueOnce(withFail("only_platform_administrator", "x", { pending_invites: [pending] }))
       .mockResolvedValueOnce(withFail("only_platform_administrator", "x", { pending_invites: [] }));
    const { rerender } = render(<MemoryRouter><ApprovalReadinessPanel refreshKey={0} /></MemoryRouter>);
    expect(await screen.findByText(/Rae \(rae@example\.test\) can approve this once/)).toBeInTheDocument();
    rerender(<MemoryRouter><ApprovalReadinessPanel refreshKey={1} /></MemoryRouter>);
    await waitFor(() => expect(screen.queryByText(/Rae \(rae@example\.test\) can approve/)).toBeNull());
    expect(get).toHaveBeenCalledTimes(2);
  });

  it("compact: one line per approver and the owner route collapsed", async () => {
    get.mockResolvedValue({ ...base, can_approve_own_items: false, other_active_platform_admins: [{ email: "info@zoikobilling.test" }] });
    render(<MemoryRouter><ApprovalReadinessPanel compact /></MemoryRouter>);
    expect(await screen.findByTestId("approvers")).toHaveTextContent("✓ info@zoikobilling.test can approve your requests");
    expect(screen.getByTestId("self-approval")).not.toHaveAttribute("open");
  });

  it("lists held platform-role changes and who can approve each (24 Dec 2026)", async () => {
    get.mockResolvedValue({ ...base, can_approve_own_items: false, other_active_platform_admins: [{ email: "b@x.test" }],
      pending_role_changes: [
        { id: 1, target_email: "tess@x.test", grant_roles: ["tax_publisher"], gates: null, requested_by_you: true, you_can_decide: false,
          approvers: [{ name: "Ben Staff", email: "b@x.test" }, { name: "Cy Staff", email: "c@x.test" }] },
        { id: 2, target_email: "gil@x.test", grant_roles: [], gates: ["G1", "G3"], requested_by_you: false, you_can_decide: true, approvers: [] },
      ] });
    render(<MemoryRouter><ApprovalReadinessPanel compact /></MemoryRouter>);
    const list = await screen.findByTestId("pending-role-changes");
    expect(list).toHaveTextContent("Role change for tess@x.test (Adds Tax Publisher): you proposed it; Ben Staff (b@x.test) or Cy Staff (c@x.test) can approve.");
    expect(list).toHaveTextContent("Role change for gil@x.test (gates G1, G3): you can approve it.");
  });
});
