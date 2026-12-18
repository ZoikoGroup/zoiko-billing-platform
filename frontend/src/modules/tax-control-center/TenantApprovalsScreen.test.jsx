import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./taxComplianceService", () => ({
  listTenantApprovals: vi.fn(),
  decideTenantProposal: vi.fn(),
  getTenantEvidenceReference: vi.fn(),
  openTenantEvidenceDocument: vi.fn(),
}));

vi.mock("./migrationConfirmService", () => ({
  listRegimeMigrationCards: vi.fn().mockResolvedValue({ items: [], recent_rollbacks: [] }),
  decideRegimeMigration: vi.fn(),
}));

import * as svc from "./taxComplianceService";
import TenantApprovalsScreen from "./TenantApprovalsScreen";

const basis = { kind: "legal_basis", id: 7, status: "PROPOSED", organization_name: "Acme Ltd",
  seller_entity: { legal_name: "Acme UK Ltd", country_code: "GB" },
  market: { jurisdiction_code: "GB", tax_type: "VAT", effective_from: "2027-01-01", effective_to: null },
  legal_basis: "Non-established taxable person", evidence_attached: true, proposed_by: 3,
  proposed_at: "2026-12-01T10:00:00Z", can_decide: true, reason_if_not: null };
const obligation = { kind: "einvoice_obligation", id: 4, status: "PROPOSED", organization_name: "Beta Ltd",
  seller_entity: { legal_name: "Beta IN Pvt", country_code: "IN" }, effective_from: "2026-04-01", effective_to: null,
  document_types: ["invoice"], evidence_attached: true, proposed_by: 3, proposed_at: "2026-12-01T10:00:00Z",
  can_decide: true, reason_if_not: null };
const regime = { kind: "regime_change", id: 2, status: "PROPOSED", organization_name: "Gamma", seller_entity: { legal_name: "G", country_code: "GB" },
  from_regime: "TENANT_MANAGED", to_regime: "GOVERNED", proposed_by: 3, proposed_at: "2026-12-01T10:00:00Z", can_decide: true };

beforeEach(() => vi.clearAllMocks());

describe("Tenant approvals: e-invoice obligations and evidence view (R2-14)", () => {
  it("lists an e-invoice obligation and shows no evidence reference in the list", async () => {
    svc.listTenantApprovals.mockResolvedValue({ items: [obligation] });
    render(<TenantApprovalsScreen />);
    expect(await screen.findByText("Beta Ltd")).toBeInTheDocument();
    expect(screen.getByText(/E-invoice obligation/)).toBeInTheDocument();
    expect(svc.getTenantEvidenceReference).not.toHaveBeenCalled();
  });

  it("View evidence fetches the audited view only on click and can open the document", async () => {
    svc.listTenantApprovals.mockResolvedValue({ items: [basis] });
    svc.getTenantEvidenceReference.mockResolvedValue({ sources: [{ source: "legal_basis", evidence_ref: "DMS-REF-42", document_attached: true }] });
    render(<TenantApprovalsScreen />);
    const user = userEvent.setup();
    await screen.findByText("Acme Ltd");
    expect(svc.getTenantEvidenceReference).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "View evidence" }));
    expect(await screen.findByText(/DMS-REF-42/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Open supporting document" }));
    await waitFor(() => expect(svc.openTenantEvidenceDocument).toHaveBeenCalledWith(expect.objectContaining({ id: 7 }), "legal_basis"));
  });

  it("shows a refused evidence view as an error", async () => {
    svc.listTenantApprovals.mockResolvedValue({ items: [basis] });
    svc.getTenantEvidenceReference.mockRejectedValue(new Error("Evidence not found"));
    render(<TenantApprovalsScreen />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "View evidence" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Evidence not found/);
  });

  it("a regime change has no evidence action", async () => {
    svc.listTenantApprovals.mockResolvedValue({ items: [regime] });
    render(<TenantApprovalsScreen />);
    await screen.findByText("Gamma");
    expect(screen.queryByRole("button", { name: "View evidence" })).toBeNull();
  });
});
