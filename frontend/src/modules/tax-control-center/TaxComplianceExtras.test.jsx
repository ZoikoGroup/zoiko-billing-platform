import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const current = { user: null };
vi.mock("../../api/client", () => ({ getStoredUser: () => current.user }));
vi.mock("./taxComplianceService", () => ({
  listTenantApprovals: vi.fn(),
  decideTenantProposal: vi.fn(),
  getComplianceDashboard: vi.fn(),
  listCertificationScopes: vi.fn(),
  createCertificationScope: vi.fn(),
  signCertificationGate: vi.fn(),
  transitionCertificationScope: vi.fn(),
  setCertificationFlag: vi.fn(),
}));

import * as svc from "./taxComplianceService";
import { CertificationPage, ComplianceDashboardPage, TenantApprovalsPage } from "./TaxComplianceExtras";

const wrap = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>);

const gate = (g, name, extra = {}) => ({ gate: g, name, result: "NOT_RUN", can_sign: false, ...extra });
const scope = (myGates) => ({
  id: 1, title: "UK VAT B2B", state: "INVENTORY", decision: "NO_GO", blocking: { G1: "NOT RUN" },
  jurisdiction_code: "GB", scenario: "b2b", tax_route: "native", fx_policy: "none", payment_model: "connect",
  document_capability: "none", pack_version: "v1", seller_ref: "••••1234",
  flags: Object.fromEntries(["PAYMENTS", "TAX_NATIVE", "TAX_PROVIDER", "TENANT_MANAGED", "E_INVOICE", "REPORTING"].map((f) => [f, false])),
  effective_flags: Object.fromEntries(["PAYMENTS", "TAX_NATIVE", "TAX_PROVIDER", "TENANT_MANAGED", "E_INVOICE", "REPORTING"].map((f) => [f, false])),
  gates: ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8"].map((g) => gate(g, `Gate ${g}`, { can_sign: myGates.includes(g) })),
});

beforeEach(() => {
  vi.clearAllMocks();
  current.user = null;
});

describe("page guards mirror the backend roles", () => {
  it("Tenant Approvals is for the tenant tax approver only", () => {
    svc.listTenantApprovals.mockResolvedValue({ items: [] });
    for (const role of ["platform_administrator", "tax_publisher", "auditor", "release_signatory"]) {
      current.user = { id: 1, platform_role: role };
      const { unmount } = wrap(<TenantApprovalsPage />);
      expect(screen.getByRole("alert")).toHaveTextContent(/No access to Tenant Approvals/);
      unmount();
    }
    expect(svc.listTenantApprovals).not.toHaveBeenCalled();
  });

  it("Compliance Dashboard shows to approver, publisher and auditor and nobody else", async () => {
    svc.getComplianceDashboard.mockResolvedValue({ totals: { pending_approvals: 1, registrations_expiring: 0, invoices_blocked: 2 },
      expiry_window_days: 30, items: [{ organization_id: 1, organization_name: "Acme", pending_approvals: 1, registrations_expiring: 0, invoices_blocked: 2 }] });
    for (const role of ["platform_administrator", "reliability_operator", "release_signatory", "tax_reviewer"]) {
      current.user = { id: 1, platform_role: role };
      const { unmount } = wrap(<ComplianceDashboardPage />);
      expect(screen.getByRole("alert")).toBeInTheDocument();
      unmount();
    }
    for (const role of ["tenant_tax_approver", "tax_publisher", "auditor"]) {
      current.user = { id: 1, platform_role: role };
      const { unmount } = wrap(<ComplianceDashboardPage />);
      expect(await screen.findByText("Acme")).toBeInTheDocument();
      unmount();
    }
  });

  it("Certification & Release is closed to everyone but signatory, publisher and auditor", () => {
    svc.listCertificationScopes.mockResolvedValue({ items: [], my_gates: [] });
    for (const role of ["platform_administrator", "tax_reviewer", "tenant_tax_approver"]) {
      current.user = { id: 1, platform_role: role };
      const { unmount } = wrap(<CertificationPage />);
      expect(screen.getByRole("alert")).toBeInTheDocument();
      unmount();
    }
  });
});

describe("Tenant approvals", () => {
  it("shows the redacted facts and why a decision is unavailable", async () => {
    current.user = { id: 9, platform_role: "tenant_tax_approver" };
    svc.listTenantApprovals.mockResolvedValue({ items: [{
      kind: "activation", id: 5, status: "PROPOSED", organization_name: "Acme Ltd",
      seller_entity: { legal_name: "Acme UK Ltd", country_code: "GB" },
      market: { jurisdiction_code: "GB", tax_type: "VAT", transaction_class: "B2B_SERVICES", mode: "NATIVE_RULEPACK_APPROVED", effective_from: "2027-01-01" },
      registration: { registration_number: "••••6789", status: "ACTIVE", verification_status: "VERIFIED", valid_from: "2020-01-01", valid_to: null },
      market_published: true, market_gates: {}, proposed_by: 9, proposed_at: "2026-12-01T10:00:00Z",
      can_decide: false, reason_if_not: "You proposed this change.",
    }] });
    wrap(<TenantApprovalsPage />);
    expect(await screen.findByText("Acme Ltd")).toBeInTheDocument();
    expect(screen.getByText(/••••6789/)).toBeInTheDocument();
    expect(screen.getAllByText(/You proposed this change\./).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
  });
});

describe("Certification & Release roles", () => {
  it("a signatory sees Sign only on assigned gates and no flag switches without G8", async () => {
    current.user = { id: 2, platform_role: "release_signatory" };
    svc.listCertificationScopes.mockResolvedValue({ items: [scope(["G1", "G2"])], my_gates: ["G1", "G2"] });
    wrap(<CertificationPage />);
    await screen.findByText("UK VAT B2B");
    const signButtons = screen.getAllByRole("button", { name: /^Sign G/ });
    expect(signButtons.map((b) => b.getAttribute("aria-label"))).toEqual(["Sign G1 for UK VAT B2B", "Sign G2 for UK VAT B2B"]);
    expect(screen.queryByRole("button", { name: /Turn .* on/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Register scope" })).toBeInTheDocument();
  });

  it("the G8 signatory can switch flags", async () => {
    current.user = { id: 3, platform_role: "release_signatory" };
    svc.listCertificationScopes.mockResolvedValue({ items: [scope(["G8"])], my_gates: ["G8"] });
    wrap(<CertificationPage />);
    await screen.findByText("UK VAT B2B");
    expect(screen.getAllByRole("button", { name: /^Turn .* on for UK VAT B2B/ })).toHaveLength(6);
  });

  it.each(["tax_publisher", "auditor"])("%s is read-only: no sign, flag, register or move actions", async (role) => {
    current.user = { id: 4, platform_role: role };
    svc.listCertificationScopes.mockResolvedValue({ items: [scope([])], my_gates: [] });
    wrap(<CertificationPage />);
    await screen.findByText("UK VAT B2B");
    expect(screen.getByText(/read-only access/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Sign|Turn|Register|Move/ })).toBeNull();
    expect(screen.getAllByText(/NO-GO/).length).toBeGreaterThan(0);
    await waitFor(() => expect(svc.listCertificationScopes).toHaveBeenCalled());
  });
});
