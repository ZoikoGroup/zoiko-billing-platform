import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

vi.mock("../../service/commercialService", () => ({
  getRolloutConsole: vi.fn(), setRolloutFlag: vi.fn(), rolloutBackToAudit: vi.fn(), confirmRolloutChange: vi.fn(),
  rejectRolloutChange: vi.fn(), declineRolloutAsk: vi.fn(), withdrawRolloutChange: vi.fn(), getRoleAlignmentReport: vi.fn(),
}));
import RolloutControlsPage, { groupFlags } from "./RolloutControlsPage";
import RoleAlignmentPage from "./RoleAlignmentPage";
import { getRolloutConsole, setRolloutFlag, rolloutBackToAudit, confirmRolloutChange, rejectRolloutChange, declineRolloutAsk, getRoleAlignmentReport } from "../../service/commercialService";

const flag = (over = {}) => ({
  key: "debit_note.approval", label: "Debit note waits for the Finance Approver", kind: "approval", modes: ["off", "audit", "enforce"],
  default: "off", mode: "audit", source: "global", would_count: 4, count_note: "x", tenants: [], pending: [], ...over,
});
const data = (over = {}) => ({
  flags: [flag()], certification: [{ key: "REPORTING", label: "Certification: REPORTING", mode: "audit", source: "default" }],
  organizations: [{ id: 7, name: "Pilot Ltd", code: "PIL" }], can_manage: true, me: 1, ...over,
});
const renderPage = (at = "/super-admin/rollout-controls?view=advanced") => render(<MemoryRouter initialEntries={[at]}><RolloutControlsPage /></MemoryRouter>);
beforeEach(() => vi.clearAllMocks());

describe("Rollout controls", () => {
  it("shows each flag with its mode, source and count, and the certification flags as a link", async () => {
    getRolloutConsole.mockResolvedValue(data());
    renderPage();
    const card = await screen.findByTestId("flag-debit_note.approval");
    expect(card).toHaveTextContent("Audit (count only)");
    expect(card).toHaveTextContent("set here");
    expect(card).toHaveTextContent("Would have blocked (last 30 days): 4");
    expect(screen.getByRole("link", { name: "Open Certification modes" })).toBeInTheDocument();
  });

  it("is read-only for a release signatory or auditor", async () => {
    getRolloutConsole.mockResolvedValue(data({ can_manage: false }));
    renderPage();
    await screen.findByTestId("flag-debit_note.approval");
    expect(screen.getByRole("note")).toHaveTextContent(/Only a platform administrator changes them/);
    expect(screen.queryByRole("button", { name: /Change mode|second confirmation|Back to/ })).not.toBeInTheDocument();
  });

  it("asks for a second confirmation when the new mode is enforce, and sends the tenant and reason", async () => {
    getRolloutConsole.mockResolvedValue(data());
    setRolloutFlag.mockResolvedValue({ state: "pending_confirmation", change: { id: 3 } });
    renderPage();
    const card = await screen.findByTestId("flag-debit_note.approval");
    await userEvent.selectOptions(within(card).getByLabelText("Applies to"), "7");
    await userEvent.selectOptions(within(card).getByLabelText("New mode"), "enforce");
    await userEvent.type(within(card).getByLabelText("Reason (audited)"), "Pilot tenant is ready");
    await userEvent.click(within(card).getByRole("button", { name: "Ask for a second confirmation" }));
    await waitFor(() => expect(setRolloutFlag).toHaveBeenCalledWith("debit_note.approval", expect.objectContaining({ organization_id: 7, mode: "enforce", reason: "Pilot tenant is ready" })));
    expect(await screen.findByRole("status")).toHaveTextContent(/second platform administrator must confirm/);
  });

  it("lets a different administrator confirm, but not the one who asked", async () => {
    const pending = { id: 3, requested_by: 1, to: "enforce", reason: "Go", organization_id: null };
    getRolloutConsole.mockResolvedValue(data({ flags: [flag({ pending: [pending] })] }));
    confirmRolloutChange.mockResolvedValue({ state: "applied" });
    const { unmount } = renderPage();
    const mine = await screen.findByTestId("pending-3");
    expect(mine).toHaveTextContent("You asked for this");
    expect(within(mine).queryByRole("button", { name: "Confirm" })).not.toBeInTheDocument();
    unmount();
    getRolloutConsole.mockResolvedValue(data({ me: 2, flags: [flag({ pending: [pending] })] }));
    renderPage();
    await userEvent.click(within(await screen.findByTestId("pending-3")).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(confirmRolloutChange).toHaveBeenCalledWith(3, expect.any(Object)));
  });

  it("goes back to audit with one person, using the reason", async () => {
    getRolloutConsole.mockResolvedValue(data({ flags: [flag({ mode: "enforce" })] }));
    rolloutBackToAudit.mockResolvedValue({ state: "applied" });
    renderPage();
    const card = await screen.findByTestId("flag-debit_note.approval");
    const emergency = within(card).getByRole("button", { name: /Back to audit now/ });
    expect(emergency).toBeDisabled();
    await userEvent.type(within(card).getByLabelText("Reason (audited)"), "Held wrongly");
    await userEvent.click(emergency);
    await waitFor(() => expect(rolloutBackToAudit).toHaveBeenCalledWith("debit_note.approval", expect.objectContaining({ reason: "Held wrongly" })));
  });
});

describe("Rollout controls: intro, badges, groups, merged Summary tab", () => {
  const INTRO = "Off = today's behaviour. Audit = nothing blocked, we only count what would be blocked. Enforce = the rule blocks or holds. Changes need a reason; Enforce needs a second admin.";
  const f = (key, mode = "off", extra = {}) => flag({ key, label: key, mode, ...extra });

  it("shows the short intro", async () => {
    getRolloutConsole.mockResolvedValue(data());
    renderPage();
    expect(await screen.findByTestId("rollout-intro")).toHaveTextContent(INTRO);
  });

  it("shows each rule's mode as a badge: Off, Audit, Enforce (and On for the switch rules)", async () => {
    getRolloutConsole.mockResolvedValue(data({ flags: [f("customer.hard_delete", "off"), f("product.bulk_delete", "audit"), f("invoice.bulk_delete_drafts", "enforce"), f("india_einvoice_exports", "on", { modes: ["off", "on"] })] }));
    renderPage();
    const badge = async (key) => within(await screen.findByTestId(`flag-${key}`)).getByTestId("mode-badge");
    expect((await badge("customer.hard_delete")).dataset.mode).toBe("off");
    expect((await badge("customer.hard_delete")).className).toMatch(/slate/);
    expect((await badge("product.bulk_delete")).className).toMatch(/amber/);
    expect((await badge("invoice.bulk_delete_drafts")).className).toMatch(/emerald/);
    expect((await badge("india_einvoice_exports")).className).toMatch(/emerald/);
    expect(await badge("product.bulk_delete")).toHaveTextContent("Audit");
  });

  it("groups the rules by area and puts anything unknown under Other", async () => {
    getRolloutConsole.mockResolvedValue(data({ flags: [f("stripe_connect.manage"), f("tax_registration.write"), f("customer.hard_delete"), f("debit_note.approval"), f("ops_baseline.alerts"), f("brand_new_rule")] }));
    renderPage();
    await screen.findByTestId("group-Stripe");
    const names = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(names.slice(0, 5)).toEqual(["Stripe", "Tax", "Customers & products", "Finance Approver", "Other"]);
    expect(within(screen.getByTestId("group-Stripe")).getByTestId("flag-stripe_connect.manage")).toBeInTheDocument();
    expect(within(screen.getByTestId("group-Tax")).getByTestId("flag-tax_registration.write")).toBeInTheDocument();
    expect(within(screen.getByTestId("group-Customers & products")).getByTestId("flag-customer.hard_delete")).toBeInTheDocument();
    expect(within(screen.getByTestId("group-Finance Approver")).getByTestId("flag-debit_note.approval")).toBeInTheDocument();
    const other = screen.getByTestId("group-Other");
    expect(within(other).getByTestId("flag-ops_baseline.alerts")).toBeInTheDocument();
    expect(within(other).getByTestId("flag-brand_new_rule")).toBeInTheDocument();
  });

  it("every registry rule lands in a named group except the deliberate 'Other' ones", () => {
    const keys = ["stripe_connect.manage", "stripe_webhook.replay", "provider_credentials.manage", "accounting_export.use", "payout_reconciliation.manage", "tax_registration.write", "tax_activation.propose", "customer.hard_delete", "product.bulk_delete", "invoice.bulk_delete_drafts", "legal_basis.propose", "tax_activation.checker", "debit_note.approval", "tax_adjustment.approval", "export_setup.approval", "org_users.last_admin_guard", "tenant_period_close", "approval_threshold.apply", "tenant_regime_migration", "india_sac_digits_by_turnover", "india_einvoice_exports", "india_2027_einvoice_notice", "india_einvoice_inv01_v12"];
    const groups = groupFlags(keys.map((k) => f(k)));
    expect(groups.flatMap((g) => g.items).length).toBe(keys.length);
    expect(groups.find((g) => g.name === "Other").items.map((x) => x.key).sort()).toEqual(["accounting_export.use", "org_users.last_admin_guard", "tenant_period_close"]);
  });

  it("puts the billing rules under a Billing area, not Other", () => {
    const groups = groupFlags([f("billing.discount_before_tax"), f("billing.contract_subscription_lines"), f("brand_new_rule")]);
    expect(groups.map((g) => g.name)).toEqual(["Billing", "Other"]);
    expect(groups[0].items.map((x) => x.key)).toEqual(["billing.discount_before_tax", "billing.contract_subscription_lines"]);
  });

  it("renames 'Would count' to 'Would have blocked (last N days)' on the card and the tenant table", async () => {
    getRolloutConsole.mockResolvedValue(data({ flags: [f("customer.hard_delete", "audit", { would_count: 2, tenants: [{ organization_id: 7, organization: "Pilot Ltd", organization_code: "PIL", mode: "audit", would_count: 1, reason: "r" }] })] }));
    renderPage();
    const card = await screen.findByTestId("flag-customer.hard_delete");
    expect(card).toHaveTextContent("Would have blocked (last 30 days): 2");
    expect(within(card).getByRole("columnheader", { name: "Would have blocked (last 30 days)" })).toBeInTheDocument();
    expect(screen.queryByText(/Would count/)).toBeNull();
  });

  it("has Simple, Advanced and Summary tabs; Simple is current at /super-admin/rollout-controls, Summary at /super-admin/role-alignment", async () => {
    getRolloutConsole.mockResolvedValue(data());
    const { unmount } = render(<MemoryRouter><RolloutControlsPage /></MemoryRouter>);
    expect(screen.getByRole("heading", { name: "Rollout controls", level: 1 })).toBeInTheDocument();
    expect(screen.getByTestId("tab-simple")).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("tab-rules")).toHaveAttribute("href", "/super-admin/rollout-controls?view=advanced");
    expect(screen.getByTestId("tab-summary")).toHaveAttribute("href", "/super-admin/role-alignment");
    unmount();
    getRoleAlignmentReport.mockResolvedValue({ mode: "off", modes_by_action: {}, action_labels: {}, totals_by_action: {}, items: [], tenants_without_finance_approver: [] });
    render(<MemoryRouter><RoleAlignmentPage /></MemoryRouter>);
    expect(screen.getByTestId("tab-summary")).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("tab-simple")).toHaveAttribute("href", "/super-admin/rollout-controls");
    expect(await screen.findByText("Mode of each rule")).toBeInTheDocument();
  });
});

describe("Rollout controls: Simple tab and what waits (items 220 and 233)", () => {
  const move = (over = {}) => flag({ key: "tenant_regime_migration", label: "Tenant move from legacy to governed tax", kind: "tax_migration", modes: ["off", "on"], mode: "off", ...over });
  const pending = { id: 3, flag: "tenant_regime_migration", requested_by: 1, requested_by_label: "Pat Admin (pat@example.com)", requested_at: "2026-12-29T10:00:00+00:00", to: "on", reason: "Pilot is ready", organization_id: 7, organization: "Pilot Ltd",
    label: "Tenant move", who_can_confirm: ["Sam Second (sam@example.com)"] };
  const orgs = [{ id: 7, name: "Pilot Ltd", code: "PIL" }, { id: 8, name: "Test AU Pty Ltd", code: "TAU" }];
  const simple = () => renderPage("/super-admin/rollout-controls");

  it("says who each switch is on for in plain words, and leaves technical rules to Advanced", async () => {
    getRolloutConsole.mockResolvedValue(data({ flags: [
      move({ tenants: [{ organization_id: 7, organization: "Pilot Ltd", mode: "on" }] }), flag({ mode: "enforce", tenants: [{ organization_id: 8, organization: "Test AU Pty Ltd", mode: "off" }] }),
      flag({ key: "tax_policy_approval.AU", modes: ["off", "on"], mode: "off" }), flag({ key: "zoikosuite.outbox_recording", modes: ["off", "on"] })] }));
    simple();
    const on = async (key) => within(await screen.findByTestId(`switch-${key}`)).getByTestId("on-for");
    expect(await on("tenant_regime_migration")).toHaveTextContent("Pilot Ltd");
    expect(await on("debit_note.approval")).toHaveTextContent("Everyone except Test AU Pty Ltd");
    expect(await on("tax_policy_approval.AU")).toHaveTextContent("Nobody");
    expect(screen.queryByText(/zoikosuite/)).toBeNull();
    expect(screen.queryByTestId("flag-debit_note.approval")).toBeNull();
  });

  it("turns a switch on for several organizations with one reason, and says first who must confirm", async () => {
    getRolloutConsole.mockResolvedValue(data({ flags: [move()], organizations: orgs, second_admins: ["Sam Second (sam@example.com)"] }));
    setRolloutFlag.mockResolvedValue({ state: "pending_confirmation", items: [{ organization_id: 7, state: "pending_confirmation" }, { organization_id: 8, state: "unchanged", message: "already on here." }] });
    simple();
    await userEvent.click(await screen.findByRole("button", { name: /Turn on for/ }));
    const form = screen.getByRole("form", { name: /Turn on/ });
    expect(within(form).getByTestId("second-person")).toHaveTextContent("Sam Second (sam@example.com)");
    const ask = within(form).getByRole("button", { name: "Ask for the second confirmation" });
    expect(ask).toHaveAccessibleDescription("Choose at least one organization.");
    await userEvent.click(within(form).getByRole("checkbox", { name: /Pilot Ltd/ }));
    await userEvent.type(within(form).getByLabelText("Find an organization"), "test au");
    expect(within(form).getByRole("checkbox", { name: /Pilot Ltd/ })).toBeChecked();       // a chosen one stays visible
    await userEvent.click(within(form).getByRole("checkbox", { name: /Test AU/ }));
    await userEvent.type(within(form).getByLabelText(/Reason/), "Both are ready");
    await userEvent.click(ask);
    await waitFor(() => expect(setRolloutFlag).toHaveBeenCalledWith("tenant_regime_migration", expect.objectContaining({ organization_ids: [7, 8], mode: "on", reason: "Both are ready" })));
    expect(await screen.findByRole("status")).toHaveTextContent(/Waiting for a different platform administrator.*Test AU Pty Ltd: already on here/);
  });

  it("lists what waits on every tab with the organization, who asked and who may confirm; the requester only withdraws", async () => {
    getRoleAlignmentReport.mockResolvedValue({ mode: "off", modes_by_action: {}, action_labels: {}, totals_by_action: {}, items: [], tenants_without_finance_approver: [] });
    for (const at of ["simple", "advanced", "summary"]) {
      getRolloutConsole.mockResolvedValue(data({ flags: [move()], pending: [pending], me: 1 }));
      const { unmount } = at === "summary" ? render(<MemoryRouter><RoleAlignmentPage /></MemoryRouter>) : renderPage(`/super-admin/rollout-controls${at === "advanced" ? "?view=advanced" : ""}`);
      const box = await screen.findByTestId("waiting-3");
      expect(box).toHaveTextContent("For Pilot Ltd"); expect(box).toHaveTextContent("Sam Second (sam@example.com)");
      expect(within(box).queryByRole("button", { name: "Confirm" })).toBeNull();
      expect(within(box).getByRole("button", { name: "Withdraw my request" })).toBeInTheDocument();
      unmount();
    }
    getRolloutConsole.mockResolvedValue(data({ flags: [move()], pending: [pending], me: 2 }));
    confirmRolloutChange.mockResolvedValue({ state: "applied" });
    renderPage("/super-admin/rollout-controls?change=3");
    const box = await screen.findByTestId("waiting-3");
    await waitFor(() => expect(box).toHaveFocus());                                                        // the link in My actions opens it
    expect(box).toHaveTextContent("Asked by Pat Admin (pat@example.com)");
    await userEvent.click(within(box).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(confirmRolloutChange).toHaveBeenCalledWith(3, expect.any(Object)));
  });

  it("item 390: Reject asks for its reason only after the click, on both views", async () => {
    rejectRolloutChange.mockResolvedValue({ state: "rejected" });
    for (const at of ["", "?view=advanced"]) {
      rejectRolloutChange.mockClear();
      getRolloutConsole.mockResolvedValue(data({ flags: [move()], pending: [pending], me: 2 }));
      const { unmount } = renderPage(`/super-admin/rollout-controls${at}`);
      const box = await screen.findByTestId("waiting-3");
      expect(within(box).queryByLabelText(/Why reject it/)).toBeNull();
      await userEvent.click(within(box).getByRole("button", { name: "Reject" }));
      expect(within(box).getByRole("button", { name: "Confirm reject" })).toBeDisabled();
      await userEvent.type(within(box).getByLabelText(/Why reject it/), "Not ready for this yet");
      await userEvent.click(within(box).getByRole("button", { name: "Confirm reject" }));
      await waitFor(() => expect(rejectRolloutChange).toHaveBeenCalledWith(3, expect.objectContaining({ reason: "Not ready for this yet" })));
      unmount();
    }
  });

  it("item 225: an organization's request opens the ready-filled form, or is declined with a reason", async () => {
    const ask = { id: 9, flag: "tenant_regime_migration", organization_id: 8, organization: "Test AU Pty Ltd", requested_by_label: "Olly Admin", reason: "Ready to start automatic GST" };
    getRolloutConsole.mockResolvedValue(data({ flags: [move()], organizations: orgs, asked: [ask] }));
    setRolloutFlag.mockResolvedValue({ state: "pending_confirmation" });
    declineRolloutAsk.mockResolvedValue({});
    simple();
    let box = await screen.findByTestId("asked-9");
    await userEvent.click(within(box).getByRole("button", { name: "Decline" }));
    await userEvent.type(within(box).getByLabelText(/Reason for declining/), "Not in the pilot");
    await userEvent.click(within(box).getByRole("button", { name: "Decline the request" }));
    await waitFor(() => expect(declineRolloutAsk).toHaveBeenCalledWith(9, "Not in the pilot"));
    box = await screen.findByTestId("asked-9");
    await userEvent.click(within(box).getByRole("button", { name: "Cancel" }));
    await userEvent.click(within(box).getByRole("button", { name: "Turn on for Test AU Pty Ltd" }));
    await userEvent.click(within(box).getByRole("button", { name: "Ask for the second confirmation" }));
    await waitFor(() => expect(setRolloutFlag).toHaveBeenCalledWith("tenant_regime_migration", expect.objectContaining({ organization_id: 8, mode: "on", reason: "Ready to start automatic GST" })));
  });

  it("someone who only reads sees the list without any button to change it", async () => {
    getRolloutConsole.mockResolvedValue(data({ flags: [move()], pending: [pending], can_manage: false, me: 5 }));
    simple();
    const box = await screen.findByTestId("waiting-3");
    expect(within(box).queryByRole("button")).toBeNull();
    expect(screen.queryByRole("button", { name: /Turn on for/ })).toBeNull();
  });
});
