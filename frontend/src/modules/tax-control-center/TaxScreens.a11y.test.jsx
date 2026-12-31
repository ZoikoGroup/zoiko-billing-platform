import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "../../test/a11y";

/* P2-7: automated accessibility scan (axe-core via jest-axe) of the tax screens added or changed by the global tax
 * work, against WCAG 2.0/2.1/2.2 A and AA rules. This is an automated check of what jsdom can see: it does not
 * measure colour contrast or target size (no layout engine), keyboard order, focus visibility or screen reader
 * output. docs/tax-implementation/WCAG_AUDIT.md lists what was checked by hand and what is still open. It is not
 * a conformance claim. */

vi.setConfig({ testTimeout: 20000 });

// colour-contrast is switched off here only because jsdom has no canvas/layout (it would log noise and decide nothing);
// contrast is covered by hand in WCAG_AUDIT.md.
const WCAG = {
  runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
  rules: { "color-contrast": { enabled: false } },
};

const { current, tcc, exportSvc, commercial } = vi.hoisted(() => ({
  current: { user: { id: 1, platform_role: "tenant_tax_approver" } },
  tcc: Object.fromEntries([
    "listTenantApprovals", "decideTenantProposal", "getComplianceDashboard", "listCertificationScopes",
    "createCertificationScope", "signCertificationGate", "transitionCertificationScope", "setCertificationFlag",
    "listFxPolicies", "getFxStatus", "listFxRates", "approveFxPolicy", "retireFxPolicy", "createFxPolicy", "loadFxRate",
    "getSourceLicences", "getVerificationStatus",
  ].map((k) => [k, vi.fn()])),
  exportSvc: { getExportContext: vi.fn(), downloadExportPackage: vi.fn(), downloadExportJson: vi.fn(), listExportBatches: vi.fn(), listExportTargets: vi.fn(), runExport: vi.fn(), listExportDownloads: vi.fn() },
  commercial: { getWebhookInboxSummary: vi.fn(), getWebhookInboxEvents: vi.fn(), replayWebhookInboxEvent: vi.fn() },
}));

vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("./taxComplianceService", () => Object.fromEntries(Object.keys(tcc).map((k) => [k, (...a) => tcc[k](...a)])));
vi.mock("../../service/accountingExportService", () => ({
  getExportContext: (...a) => exportSvc.getExportContext(...a),
  downloadExportPackage: (...a) => exportSvc.downloadExportPackage(...a),
  downloadExportJson: (...a) => exportSvc.downloadExportJson(...a),
  listExportBatches: (...a) => exportSvc.listExportBatches(...a),
  listExportDownloads: (...a) => exportSvc.listExportDownloads(...a),
  listExportTargets: (...a) => exportSvc.listExportTargets(...a),
  runExport: (...a) => exportSvc.runExport(...a),
}));
vi.mock("../../service/commercialService", async (importOriginal) => ({
  ...(await importOriginal()),
  getWebhookInboxSummary: (...a) => commercial.getWebhookInboxSummary(...a),
  getWebhookInboxEvents: (...a) => commercial.getWebhookInboxEvents(...a),
  replayWebhookInboxEvent: (...a) => commercial.replayWebhookInboxEvent(...a),
}));

import { CertificationPage, ComplianceDashboardPage, TenantApprovalsPage } from "./TaxComplianceExtras";
import FxPolicyScreen from "./FxPolicyScreen";
import SourceLicencesScreen from "./SourceLicencesScreen";
import VerificationServicesScreen from "./VerificationServicesScreen";
import AccountingExportPage from "../organization-admin/AccountingExportPage";
import WebhookInboxPage from "../super-admin/WebhookInboxPage";

const wrap = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>);
const ALL_FLAGS = ["PAYMENTS", "TAX_NATIVE", "TAX_PROVIDER", "TENANT_MANAGED", "E_INVOICE", "REPORTING"];
const scope = (myGates = []) => ({
  id: 1, title: "UK VAT B2B", state: "INVENTORY", decision: "NO_GO", blocking: { G1: "NOT RUN" },
  jurisdiction_code: "GB", scenario: "b2b", tax_route: "native", fx_policy: "none", payment_model: "connect",
  document_capability: "none", pack_version: "v1", seller_ref: "••••1234",
  flags: Object.fromEntries(ALL_FLAGS.map((f) => [f, false])), effective_flags: Object.fromEntries(ALL_FLAGS.map((f) => [f, false])),
  gates: ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8"].map((g) => ({ gate: g, name: `Gate ${g}`, result: "NOT_RUN", can_sign: myGates.includes(g) })),
});

beforeEach(() => {
  Object.values(tcc).forEach((f) => f.mockReset());
  Object.values(exportSvc).forEach((f) => f.mockReset());
  exportSvc.getExportContext.mockResolvedValue({ organization: "Acme Ltd", seller: "Acme Ltd", destination: "File download", environment: "Production", date_format: "DD-MM-YYYY", sellers: [{ id: 1, legal_name: "Acme Ltd", country_code: "GB", is_default: true }], default_seller_id: 1, data_as_of: "2026-12-14T10:00:00+00:00" });
  exportSvc.listExportDownloads.mockResolvedValue({ items: [] });
  Object.values(commercial).forEach((f) => f.mockReset());
});
afterEach(() => cleanup());

async function expectNoViolations(container) {
  expect(await axe(container, WCAG)).toHaveNoViolations();
}

describe("the scan itself", () => {
  it("does catch a missing control name and an unlabelled input", async () => {
    const { container } = render(<div><button type="button" /><input type="text" /></div>);
    const results = await axe(container, WCAG);
    expect(results.violations.map((v) => v.id).sort()).toEqual(expect.arrayContaining(["button-name", "label"]));
  });
});

describe("axe scan of the tax and compliance screens (WCAG 2.2 A/AA rules jsdom can evaluate)", () => {
  it("Tenant Approvals", async () => {
    current.user = { id: 9, platform_role: "tenant_tax_approver" };
    tcc.listTenantApprovals.mockResolvedValue({ items: [{
      kind: "activation", id: 5, status: "PROPOSED", organization_name: "Acme Ltd",
      seller_entity: { legal_name: "Acme UK Ltd", country_code: "GB" },
      market: { jurisdiction_code: "GB", tax_type: "VAT", transaction_class: "B2B_SERVICES", mode: "NATIVE_RULEPACK_APPROVED", effective_from: "2027-01-01" },
      registration: { registration_number: "••••6789", status: "ACTIVE", verification_status: "VERIFIED", valid_from: "2020-01-01", valid_to: null },
      market_published: true, market_gates: {}, proposed_by: 3, proposed_at: "2026-12-01T10:00:00Z", can_decide: true, reason_if_not: null,
    }] });
    const { container } = wrap(<TenantApprovalsPage />);
    await screen.findByText("Acme Ltd");
    await expectNoViolations(container);
  });

  it("Compliance Dashboard", async () => {
    current.user = { id: 1, platform_role: "auditor" };
    tcc.getComplianceDashboard.mockResolvedValue({ totals: { pending_approvals: 1, registrations_expiring: 0, invoices_blocked: 2 },
      expiry_window_days: 30, items: [{ organization_id: 1, organization_name: "Acme", pending_approvals: 1, registrations_expiring: 0, invoices_blocked: 2 }] });
    const { container } = wrap(<ComplianceDashboardPage />);
    await screen.findByText("Acme");
    await expectNoViolations(container);
  });

  it("Certification & Release (signatory, assigned gates)", async () => {
    current.user = { id: 2, platform_role: "release_signatory" };
    tcc.listCertificationScopes.mockResolvedValue({ items: [scope(["G1", "G8"])], my_gates: ["G1", "G8"] });
    const { container } = wrap(<CertificationPage />);
    await screen.findByText("UK VAT B2B");
    await expectNoViolations(container);
  });

  it("Certification & Release (read-only auditor)", async () => {
    current.user = { id: 4, platform_role: "auditor" };
    tcc.listCertificationScopes.mockResolvedValue({ items: [scope([])], my_gates: [] });
    const { container } = wrap(<CertificationPage />);
    await screen.findByText("UK VAT B2B");
    await expectNoViolations(container);
  });

  it("Statutory FX policy", async () => {
    current.user = { id: 1, platform_role: "tax_publisher" };
    tcc.listFxPolicies.mockResolvedValue({ items: [{ id: 1, country_code: "CA", from_currency: "USD", to_currency: "CAD", source_name: "Fixture feed", date_rule: "TAX_POINT_DATE", fallback_days: 0, status: "DRAFT" }] });
    tcc.getFxStatus.mockResolvedValue({ items: [] });
    tcc.listFxRates.mockResolvedValue({ items: [] });
    const { container } = wrap(<FxPolicyScreen />);
    await screen.findByText("USD to CAD");
    await expectNoViolations(container);
  });

  it("Source licences", async () => {
    tcc.getSourceLicences.mockResolvedValue({ counts: { REVOKED: 1 }, items: [
      { id: 1, handoff_ref: "S11", licensor: "HMRC", terms_url: "https://example.test/l", attribution_text: "Contains public sector information", expires_at: null, effective_status: "REVOKED", status_reason: "withdrawn" },
    ], impact: { frozen_markets: [{ jurisdiction_code: "GB", tax_type: "VAT" }], frozen_packs: [] } });
    const { container } = wrap(<SourceLicencesScreen />);
    await screen.findByText(/S11: HMRC/);
    await expectNoViolations(container);
  });

  it("Verification services", async () => {
    tcc.getVerificationStatus.mockResolvedValue({ window_days: 30, services: [
      { service: "hmrc_vat", enabled: false, transport_configured: false, attempts: 0, by_outcome: {} },
      { service: "vies", enabled: true, transport_configured: true, attempts: 3, by_outcome: { VERIFIED: 2, UNAVAILABLE: 1 } },
    ] });
    const { container } = wrap(<VerificationServicesScreen />);
    await screen.findByText("HMRC VAT number check");
    await expectNoViolations(container);
  });

  it("Org Admin accounting export", async () => {
    exportSvc.listExportTargets.mockResolvedValue({ items: ["file_json", "zoikosuite"] });
    exportSvc.listExportBatches.mockResolvedValue({ items: [{ id: 1, period_start: "2026-11-01", period_end: "2026-11-30", target: "zoikosuite", records_sent: 12, records_failed: 0, reconciled: true, status: "completed" }] });
    const { container } = wrap(<AccountingExportPage />);
    await screen.findByText("12");
    await expectNoViolations(container);
  });

  it("Webhook Inbox", async () => {
    commercial.getWebhookInboxSummary.mockResolvedValue({ counts: { received: 1, processing: 0, processed: 10, failed: 2, dead_letter: 1 } });
    commercial.getWebhookInboxEvents.mockResolvedValue({ items: [
      { id: 1, event_id: "evt_1", event_type: "payment_intent.processing", environment: "test", status: "failed", processing_attempts: 2, received_at: "2026-12-01T10:00:00Z" },
    ] });
    const { container } = wrap(<WebhookInboxPage />);
    await screen.findByText("evt_1");
    await expectNoViolations(container);
  });

  it("Webhook Inbox exposes filter state, a table caption and a named replay button (fixed in P2-7)", async () => {
    commercial.getWebhookInboxSummary.mockResolvedValue({ counts: { failed: 2 } });
    commercial.getWebhookInboxEvents.mockResolvedValue({ items: [
      { id: 1, event_id: "evt_9", event_type: "payment_intent.processing", environment: "test", status: "failed", attempts: 2, received_at: "2026-12-01T10:00:00Z" },
    ] });
    wrap(<WebhookInboxPage />);
    await screen.findByText("evt_9");
    expect(screen.getByRole("group", { name: "Filter events by status" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { pressed: false }).length).toBeGreaterThanOrEqual(5);
    expect(screen.getByRole("table", { name: /Received webhook events/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Replay event evt_9" })).toBeInTheDocument();
  });

  it("Accounting export has a table caption and announces a finished export (fixed in P2-7)", async () => {
    exportSvc.listExportTargets.mockResolvedValue({ connection: { state: "CONNECTED" }, items: ["zoikosuite"], targets: [{ code: "zoikosuite", label: "ZoikoSuite", available: true }] });
    exportSvc.listExportBatches.mockResolvedValue({ items: [{ id: 1, period_start: "2026-11-01", period_end: "2026-11-30", target: "file_json", records_sent: 1, records_failed: 0, reconciled: true, status: "completed" }] });
    exportSvc.runExport.mockResolvedValue({});
    wrap(<AccountingExportPage />);
    await screen.findByRole("table", { name: "ZoikoSuite runs" });
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "01/11/2026" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "30/11/2026" } });
    fireEvent.click(screen.getByRole("button", { name: "Send to ZoikoSuite" }));
    expect(await screen.findByText(/Export finished/)).toBeInTheDocument();
    expect(screen.getAllByRole("status").some((s) => /Export finished/.test(s.textContent))).toBe(true);
  });
});
