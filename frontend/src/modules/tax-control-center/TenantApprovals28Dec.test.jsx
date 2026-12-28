import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "../../test/a11y";

vi.mock("./taxComplianceService", () => ({
  listTenantApprovals: vi.fn(), decideTenantProposal: vi.fn(), getTenantEvidenceReference: vi.fn(), openTenantEvidenceDocument: vi.fn(),
}));
vi.mock("./migrationConfirmService", () => ({ listRegimeMigrationCards: vi.fn().mockResolvedValue({ items: [], recent_rollbacks: [] }), decideRegimeMigration: vi.fn() }));

import { GATES } from "./gates";
import * as svc from "./taxComplianceService";
import TenantApprovalsScreen, { gatesSummary } from "./TenantApprovalsScreen";

/* Tenant Approvals, 28 December 2026: items 55 (who may decide), 56 (sections, gates) and 67 (a reason for every decision). */

const gates = Object.fromEntries(GATES.map((g, i) => [g.key, i === 4 ? { status: "NOT_APPLICABLE", notes: "Native rule pack, no provider" }
  : { status: "PASSED", evidence_ref: `REF-${g.no}` }]));
const card = (over = {}) => ({
  kind: "activation", id: 1, status: "PROPOSED", organization_name: "Brightwater Ltd", seller_entity: { legal_name: "Brightwater UK Ltd", country_code: "GB" },
  market: { jurisdiction_code: "GB", tax_type: "VAT", transaction_class: "B2B_DIGITAL", mode: "NATIVE_RULEPACK_APPROVED", effective_from: "2027-01-01", effective_to: null },
  registration: { registration_number: "•••••6789", status: "ACTIVE", verification_status: "UNVERIFIED", valid_from: "2020-01-01", valid_to: null },
  registrations: [{ registration_number: "•••••6789", status: "ACTIVE", valid_from: "2020-01-01", valid_to: null, approved_by: { label: "Finance Approver" } }],
  market_published: true, market_gate_details: gates, market_people: { drafted_by: "Rae Reviewer (rae@zoiko.example)", submitted_by: "Rae Reviewer (rae@zoiko.example)", published_by: "Chen Publisher (chen@zoiko.example)" },
  proposed_by: 49, proposed_by_label: "Nora Lind (nora@brightwater.example), Brightwater Ltd org admin", proposed_at: "2026-12-28T10:00:00Z",
  who_can_decide: { role: "Tenant Tax Approver", emails: ["ola@zoiko.example"] }, can_decide: true, reason_if_not: null, ...over });
const show = async (over) => { svc.listTenantApprovals.mockResolvedValue({ items: [card(over)] }); const out = render(<TenantApprovalsScreen />); await screen.findByText("Activation #1"); return out; };
const blocked = { can_decide: false, reason_if_not: "You authored or published this market; a different approver must decide tenant proposals for it." };

beforeEach(() => vi.clearAllMocks());

describe("item 55", () => {
  it("someone who may not decide sees disabled buttons and exactly one reason", async () => {
    await show(blocked);
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
    expect(screen.getAllByText(/You authored or published this market/)).toHaveLength(1);
    expect(screen.getByText(/^Approve and Reject unavailable:/)).toBeInTheDocument();
  });

  it("names who can decide, who asked and who made the market", async () => {
    await show(blocked);
    expect(screen.getByTestId("who-can-decide")).toHaveTextContent(
      "Who can decide: Tenant Tax Approvers who did not draft, submit or publish the GB VAT · Digital services to businesses market: ola@zoiko.example");
    expect(screen.getByText(/Nora Lind \(nora@brightwater\.example\), Brightwater Ltd org admin/)).toBeInTheDocument();
    expect(screen.queryByText(/user #49/)).toBeNull();
    expect(screen.getByTestId("market-people")).toHaveTextContent("Market drafted by Rae Reviewer (rae@zoiko.example), published by Chen Publisher (chen@zoiko.example).");
  });

  it("says what to do when nobody can decide", async () => {
    await show({ ...blocked, who_can_decide: { role: "Tenant Tax Approver", emails: [] } });
    expect(screen.getByTestId("who-can-decide")).toHaveTextContent("None: give someone the Tenant Tax Approver role");
  });
});

describe("item 56", () => {
  it("groups the card and sums up the gates, with the list on request", async () => {
    const { container } = await show();
    expect(screen.getAllByRole("heading", { level: 4 }).map((h) => h.textContent)).toEqual(["Organization and seller", "Market", "Registration", "Approvals"]);
    expect(screen.getByTestId("gates-summary")).toHaveTextContent("7 gates: 6 passed, 1 not applicable");
    expect(screen.queryByRole("list", { name: "Market gates" })).toBeNull();
    const toggle = screen.getByRole("button", { name: "Show gates" });
    await userEvent.click(toggle);
    const list = screen.getByRole("list", { name: "Market gates" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(7);
    expect(rows[0]).toHaveTextContent("Legal authority and usage rightsREF-01Passed");
    expect(rows[4]).toHaveTextContent("Native rule pack, no providerNot applicable");
    expect((await axe(container)).violations).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Hide gates" }));
    expect(screen.queryByRole("list", { name: "Market gates" })).toBeNull();
  });

  it("counts every status", () => {
    expect(gatesSummary([{ status: "PASSED" }, { status: "FAILED" }, { status: "NOT_STARTED" }])).toBe("3 gates: 1 passed, 1 failed, 1 not started");
    expect(gatesSummary([{ status: "PASSED" }])).toBe("1 gate: 1 passed");
  });
});

describe("item 67", () => {
  it.each([["Approve", true], ["Reject", false]])("%s asks for a reason of at least 10 characters first", async (word, approve) => {
    svc.decideTenantProposal.mockResolvedValue({ status: "DONE" });
    await show();
    await userEvent.click(screen.getByRole("button", { name: word }));
    const dialog = await screen.findByRole("dialog", { name: `${word}: Activation #1` });
    expect(svc.decideTenantProposal).not.toHaveBeenCalled();
    const box = within(dialog).getByLabelText(/^Reason/);
    await userEvent.type(box, "too short");
    await userEvent.click(within(dialog).getByRole("button", { name: word }));
    expect(svc.decideTenantProposal).not.toHaveBeenCalled();
    await userEvent.type(box, ", now long enough");
    await userEvent.click(within(dialog).getByRole("button", { name: word }));
    await waitFor(() => expect(svc.decideTenantProposal).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }), approve, { reason: "too short, now long enough" }));
  });

  it("Cancel sends nothing", async () => {
    await show();
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(svc.decideTenantProposal).not.toHaveBeenCalled();
  });
});
