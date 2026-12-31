import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "../../test/a11y";

vi.mock("./taxComplianceService", () => ({
  listTenantApprovals: vi.fn(), decideTenantProposal: vi.fn(), getTenantEvidenceReference: vi.fn(), openTenantEvidenceDocument: vi.fn(),
  listTenantBundles: vi.fn(), decideTenantBundle: vi.fn(), listPolicyApprovals: vi.fn(), reversePolicyApproval: vi.fn(),
}));
vi.mock("./migrationConfirmService", () => ({ listRegimeMigrationCards: vi.fn(), decideRegimeMigration: vi.fn() }));

import { listRegimeMigrationCards } from "./migrationConfirmService";
import * as svc from "./taxComplianceService";
import TenantApprovalsScreen from "./TenantApprovalsScreen";

/* Items 231 (one decision per country setup) and 232 (what policy approved), 29 December 2026. */
const part = (id, label, over = {}) => ({ key: `activation:${id}`, kind: "activation", id, label, effective_from: "2026-12-29", can_decide: true, reason_if_not: null, who_can_decide: ["ola@zoiko.example"], problems: [], ...over });
const move = (over = {}) => ({ ...part(9, "Move to automatic GST"), key: "regime_migration:9", kind: "regime_migration", ...over });
const bundle = (over = {}) => ({
  id: 27, organization_name: "Test Org", seller_entity: { legal_name: "Test AU Pty Ltd", country_code: "AU" }, title: "Test AU Pty Ltd: 2 sale types + move to automatic GST from 29 Dec 2026",
  parts: [part(1, "Services to businesses"), part(2, "Services to consumers"), move()], proposed_by_label: "Olly (olly@test.example)", proposed_at: "2026-12-29T09:00:00Z",
  registration: { registration_number: "•••••6789", valid_from: "2026-01-01" }, checklist: [{ key: "a", label: "Company details", status: "ok", count: 0 }, { key: "b", label: "Products without a tax code", status: "warning", count: 2 }],
  dry_run: { checked: 5, differ: 1, not_determined: 0 }, move_reason: "Ready to start", can_decide: true, note: null, ...over });
const card = (id) => ({ kind: "activation", id, status: "PROPOSED", organization_name: "Test Org", seller_entity: { legal_name: "Test AU Pty Ltd", country_code: "AU" }, market_gates: {}, proposed_at: "2026-12-29T09:00:00Z", can_decide: true });

beforeEach(() => {
  vi.clearAllMocks();
  svc.listTenantApprovals.mockResolvedValue({ items: [card(1), card(2), card(50)] });
  svc.listTenantBundles.mockResolvedValue({ items: [bundle()] });
  svc.listPolicyApprovals.mockResolvedValue({ items: [] });
  listRegimeMigrationCards.mockResolvedValue({ items: [{ id: 9, organization_name: "Test Org", readiness: [], chain: [] }], recent_rollbacks: [] });
});
const decide = async (box, button) => {
  await userEvent.click(within(box).getByRole("button", { name: button }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText(/Reason/), "Checked the setup");
  await userEvent.click(within(dialog).getByRole("button", { name: button.split(" ")[0] }));
};

describe("one decision per country setup (item 231)", () => {
  it("shows the setup once, with its checklist and dry run, and approves everything with one reason", async () => {
    svc.decideTenantBundle.mockResolvedValue({ items: [1, 2, 9].map((k) => ({ key: k, label: "x", result: "approved" })) });
    const { container } = render(<TenantApprovalsScreen focus={{ bundle: "27" }} />);
    const box = await screen.findByTestId("bundle-27");
    expect(box).toHaveFocus();                                                              // the link opens it in place
    expect(box).toHaveTextContent("5 checked, 1 would differ, 0 not determined.");
    expect(box).toHaveTextContent("Check: Products without a tax code (2)");
    expect(screen.getByText("Activation #50")).toBeInTheDocument();
    expect(screen.queryByText("Activation #1")).toBeNull();                                 // not a second time as a single card
    expect(screen.queryByText(/Move to governed tax #9/)).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
    await decide(box, "Approve all 3");
    await waitFor(() => expect(svc.decideTenantBundle).toHaveBeenCalledWith(27, { approve: true, reason: "Checked the setup",
      parts: [{ kind: "activation", id: 1 }, { kind: "activation", id: 2 }, { kind: "regime_migration", id: 9 }] }));
    expect(await screen.findByRole("status")).toHaveTextContent("Approved 3 of 3 for Test Org.");
  });

  it("an unticked sale type is left out, and a part that fails is named", async () => {
    svc.decideTenantBundle.mockResolvedValue({ items: [{ label: "Services to businesses", result: "approved" }, { label: "Move to automatic GST", result: "error", message: "The readiness checklist changed." }] });
    render(<TenantApprovalsScreen />);
    const box = await screen.findByTestId("bundle-27");
    await userEvent.click(within(box).getByRole("checkbox", { name: "Services to consumers" }));
    await decide(box, "Approve 2 of 3");
    await waitFor(() => expect(svc.decideTenantBundle.mock.calls[0][1].parts).toEqual([{ kind: "activation", id: 1 }, { kind: "regime_migration", id: 9 }]));
    expect(await screen.findByRole("alert")).toHaveTextContent("Move to automatic GST: The readiness checklist changed.");
  });

  it("a part this person may not decide is never ticked and says who can; with none, both buttons are off", async () => {
    const why = "You authored or published this market.";
    svc.listTenantBundles.mockResolvedValue({ items: [bundle({ parts: [part(1, "Services to businesses", { can_decide: false, reason_if_not: why }), move()] }),
      bundle({ id: 28, parts: [part(3, "Services to businesses", { can_decide: false, reason_if_not: why })] })] });
    render(<TenantApprovalsScreen />);
    const box = await screen.findByTestId("bundle-27");
    const tick = within(box).getByRole("checkbox", { name: "Services to businesses" });
    expect(tick).toBeDisabled(); expect(tick).not.toBeChecked();
    expect(box).toHaveTextContent("You authored or published this market. Who can: ola@zoiko.example.");
    expect(within(box).getByRole("button", { name: "Approve 1 of 2" })).toBeEnabled();
    for (const b of within(screen.getByTestId("bundle-28")).getAllByRole("button", { name: /Approve|Reject/ })) expect(b).toBeDisabled();
  });
});

describe("approved by policy (item 232)", () => {
  it("lists each one with its reason and reverses it with a reason", async () => {
    svc.listPolicyApprovals.mockResolvedValue({ items: [{ ...card(70), decision_reason: "Approved by policy: market #9 active, registration in force, checks passed", market: { jurisdiction_code: "AU", tax_type: "GST", transaction_class: "B2B_SERVICES", effective_from: "2026-12-29" }, not_you: null }] });
    svc.reversePolicyApproval.mockResolvedValue({ id: 70 });
    render(<TenantApprovalsScreen focus={{ policy: "70" }} />);
    const row = await screen.findByTestId("policy-70");
    await waitFor(() => expect(row).toHaveFocus());          // the focus is set just after the row is drawn
    expect(row).toHaveTextContent("Approved by policy: market #9 active");
    await userEvent.click(within(row).getByRole("button", { name: /Reverse/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(/Reason/), "Wrong sale type");
    await userEvent.click(within(dialog).getByRole("button", { name: "Reverse" }));
    await waitFor(() => expect(svc.reversePolicyApproval).toHaveBeenCalledWith(70, { reason: "Wrong sale type" }));
  });
});
