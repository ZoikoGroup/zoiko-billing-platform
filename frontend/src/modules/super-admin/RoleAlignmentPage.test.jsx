import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const report = vi.fn();
vi.mock("../../service/commercialService", () => ({ getRoleAlignmentReport: (...a) => report(...a), getRolloutConsole: () => Promise.reject(new Error("not needed here")) }));

import RoleAlignmentPage from "./RoleAlignmentPage";

afterEach(() => { cleanup(); report.mockReset(); });

const base = {
  mode: "off", modes_by_action: { "stripe_connect.manage": "audit", "debit_note.approval": "enforce" },
  action_labels: { "stripe_connect.manage": "Connect, sync or disconnect Stripe", "debit_note.approval": "Debit note waits for the Finance Approver" },
  totals_by_action: { "stripe_connect.manage": 3 }, items: [], tenants_without_finance_approver: [], note: "Counts only.",
};

describe("Role alignment report screen", () => {
  it("shows each rule with its mode and count, counts by organization, and who has no Finance Approver", async () => {
    report.mockResolvedValue({
      ...base,
      items: [
        { organization_id: 1, organization: "Acme Test", action: "stripe_connect.manage", action_label: "Connect, sync or disconnect Stripe", role: "billing_admin", would_refuse: 3, kind: "would_refuse", last_seen: "2026-12-15T10:00:00" },
        { organization_id: 1, organization: "Acme Test", action: "debit_note.approval", action_label: "Debit note waits for the Finance Approver", role: "hold", would_refuse: 2, kind: "would_hold", last_seen: "2026-12-15T10:00:00" },
      ],
      tenants_without_finance_approver: [{ organization_id: 2, organization: "No FA Co", organization_code: "NFA" }],
    });
    render(<MemoryRouter><RoleAlignmentPage /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText("Mode of each rule")).toBeInTheDocument());
    expect(report).toHaveBeenCalledWith(30);
    const rules = screen.getByRole("region", { name: "Modes" });
    expect(rules).toHaveTextContent("audit");
    expect(rules).toHaveTextContent("enforce");
    const byOrg = screen.getByRole("region", { name: "By organization" });
    expect(byOrg).toHaveTextContent("billing_admin");
    expect(byOrg).toHaveTextContent("hold");
    expect(screen.getByRole("region", { name: "Without a Finance Approver" })).toHaveTextContent("No FA Co");
  });

  it("says plainly when nothing was counted", async () => {
    report.mockResolvedValue(base);
    render(<MemoryRouter><RoleAlignmentPage /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText("Nothing counted in this period.")).toBeInTheDocument());
    expect(screen.getByText("Every organization has a Finance Approver.")).toBeInTheDocument();
  });

  it("shows an error when the report cannot be loaded", async () => {
    report.mockRejectedValue(new Error("nope"));
    render(<MemoryRouter><RoleAlignmentPage /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText(/nope/)).toBeInTheDocument());
  });
});
