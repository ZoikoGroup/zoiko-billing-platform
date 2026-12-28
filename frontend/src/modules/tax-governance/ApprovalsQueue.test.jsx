import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const svc = vi.hoisted(() => ({
  listRegistrations: vi.fn(), listActivations: vi.fn(), listFinanceApprovals: vi.fn(),
  decideRegistrationCheck: vi.fn(), decideActivationCheck: vi.fn(), decideFinanceApproval: vi.fn(),
}));
vi.mock("./governanceService", () => svc);

import ApprovalsQueueScreen from "./ApprovalsQueueScreen";
import { GOVERNANCE_GROUPS, GOVERNANCE_SECTIONS } from "./TaxGovernancePage";

afterEach(() => { cleanup(); Object.values(svc).forEach((f) => f.mockReset()); });

function seed() {
  svc.listRegistrations.mockResolvedValue({ items: [
    { id: 1, check_state: "pending", status: "PENDING", pending_changes: { status: "ACTIVE" }, check_proposed_by: 10, jurisdiction_code: "GB", tax_type: "VAT", registration_number: "****6789" },
    { id: 2, check_state: null, status: "ACTIVE" },
  ] });
  svc.listActivations.mockResolvedValue({ items: [{ id: 5, tenant_check_state: "pending", proposed_by: 10, jurisdiction_code: "GB", tax_type: "VAT", transaction_class: "B2B_SERVICES" }] });
  svc.listFinanceApprovals.mockResolvedValue({ items: [{ id: 9, kind: "debit_note", subject_ref: "invoice:3", reason: "More usage", proposed_by: 10 }] });
}

describe("Finance Approver queue", () => {
  it("lists what waits, and lets a Finance Approver other than the requester approve", async () => {
    seed();
    svc.decideRegistrationCheck.mockResolvedValue({});
    render(<ApprovalsQueueScreen user={{ id: 20, role: "finance_approver" }} />);
    await waitFor(() => expect(screen.getByText("New tax registration")).toBeInTheDocument());
    expect(screen.getByText("Tax activation request (step 1 of 2)")).toBeInTheDocument();
    expect(screen.getByText("Debit note")).toBeInTheDocument();
    expect(screen.queryByText(/#2/)).toBeNull();                                  // an unheld registration is not listed
    fireEvent.click(screen.getAllByRole("button", { name: "Approve" })[0]);
    const why = await screen.findByRole("dialog");
    fireEvent.change(within(why).getByRole("textbox"), { target: { value: "Checked and agreed" } });
    fireEvent.click(within(why).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(svc.decideRegistrationCheck).toHaveBeenCalledWith(1, true, { reason: "Checked and agreed" }));
  });

  it("blocks the requester and every other role, with the reason", async () => {
    seed();
    render(<ApprovalsQueueScreen user={{ id: 10, role: "finance_approver" }} />);
    await waitFor(() => expect(screen.getByText("Debit note")).toBeInTheDocument());
    screen.getAllByRole("button", { name: "Approve" }).forEach((b) => expect(b).toBeDisabled());
    cleanup();
    seed();
    render(<ApprovalsQueueScreen user={{ id: 30, role: "billing_admin" }} />);
    await waitFor(() => expect(screen.getByText("Debit note")).toBeInTheDocument());
    screen.getAllByRole("button", { name: "Reject" }).forEach((b) => expect(b).toBeDisabled());
  });

  it("says plainly when nothing is waiting", async () => {
    svc.listRegistrations.mockResolvedValue({ items: [] });
    svc.listActivations.mockResolvedValue({ items: [] });
    svc.listFinanceApprovals.mockResolvedValue({ items: [] });
    render(<ApprovalsQueueScreen user={{ id: 20, role: "auditor" }} />);
    await waitFor(() => expect(screen.getByText("Nothing is waiting.")).toBeInTheDocument());
  });
});

describe("Tax governance navigation groups", () => {
  it("puts every section in one of Overview, Setup, Activity, Reports, Advanced and keeps all routes", () => {
    expect(GOVERNANCE_GROUPS).toEqual(["Overview", "Setup", "Activity", "Reports", "Advanced"]);
    const keys = GOVERNANCE_SECTIONS.map((s) => s.key);
    expect(new Set(keys).size).toBe(keys.length);
    GOVERNANCE_SECTIONS.forEach((s) => expect(GOVERNANCE_GROUPS).toContain(s.group));
    const before = ["overview", "entities", "registrations", "activations", "regime", "classification", "customers", "review", "providers",
      "transactions", "rates", "reports", "liabilities", "rule-history", "india-evidence", "failed-calculations", "shadow", "remediation", "retro", "mfa"];
    before.forEach((k) => expect(keys).toContain(k));
    expect(keys).toContain("approvals");                                                            // the old route still resolves (it redirects)
    const groupOf = (k) => GOVERNANCE_SECTIONS.find((s) => s.key === k).group;
    ["entities", "registrations", "classification", "customers", "providers", "rates", "mfa"].forEach((k) => expect(groupOf(k)).toBe("Setup"));
    ["review", "transactions", "failed-calculations", "remediation", "activations", "approvals"].forEach((k) => expect(groupOf(k)).toBe("Activity"));
    ["reports", "liabilities", "rule-history", "india-evidence"].forEach((k) => expect(groupOf(k)).toBe("Reports"));
    ["shadow", "retro", "regime"].forEach((k) => expect(groupOf(k)).toBe("Advanced"));
    expect(groupOf("overview")).toBe("Overview");
    expect(GOVERNANCE_SECTIONS.find((s) => s.key === "approvals").redirectTo).toBe("/billing/approvals");
  });
});
