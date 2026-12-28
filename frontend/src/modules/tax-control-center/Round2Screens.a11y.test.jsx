import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "../../test/a11y";

/* R2-13: automated accessibility scan (axe-core via jest-axe, the shared src/test/a11y.js helper, same rule tags as
 * TaxScreens.a11y.test.jsx) of the screens added in Round 2. Scope and limits as in
 * docs/tax-implementation/WCAG_AUDIT.md: jsdom cannot measure colour contrast, target size, reflow or focus
 * visibility, so this is a check of what the DOM can show, not a conformance claim. */

vi.setConfig({ testTimeout: 30000 });

const WCAG = {
  runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
  rules: { "color-contrast": { enabled: false } },
};
async function expectNoViolations(container) {
  expect(await axe(container, WCAG)).toHaveNoViolations();
}

const m = vi.hoisted(() => ({
  user: { id: 1, platform_role: "platform_administrator", role: "org_admin" },
  auth: { role: "billing_admin" },
  platform: { listPlatformUsers: vi.fn(), getPlatformRole: vi.fn(), setPlatformRoles: vi.fn() },
  stripe: { getOnboardingStatus: vi.fn(), startAccountLink: vi.fn(), completeAccountLinkReturn: vi.fn(), listReconciliationMismatches: vi.fn(), getReconciliationOverview: vi.fn() },
  tcc: Object.fromEntries([
    "listTenantApprovals", "decideTenantProposal", "getComplianceDashboard", "listCertificationScopes", "createCertificationScope",
    "signCertificationGate", "transitionCertificationScope", "setCertificationFlag", "getEnforcementModes", "listGrandfathers", "signGrandfather",
  ].map((k) => [k, vi.fn()])),
  gov: { listDebitNotes: vi.fn(), getDebitNote: vi.fn(), voidDebit: vi.fn(), downloadDebitNotePdf: vi.fn(),
    invoiceSummary: vi.fn(), einvoice: vi.fn(), latestOperation: vi.fn(), creditable: vi.fn(), previewDebit: vi.fn(), createDebit: vi.fn(),
    downloadInvoicePdf: vi.fn(), requestQuote: vi.fn() },
  commercial: { getWebhookInboxSummary: vi.fn(), getWebhookInboxEvents: vi.fn(), replayWebhookInboxEvent: vi.fn() },
  invoice: { get: vi.fn(), listItems: vi.fn(), listStatusHistory: vi.fn(), getTimeline: vi.fn(), listCommunications: vi.fn(), finalize: vi.fn() },
}));

vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => m.user }));
vi.mock("../../service/commercialService", async (importOriginal) => ({
  ...(await importOriginal()),
  getWebhookInboxSummary: (...a) => m.commercial.getWebhookInboxSummary(...a),
  getWebhookInboxEvents: (...a) => m.commercial.getWebhookInboxEvents(...a),
  replayWebhookInboxEvent: (...a) => m.commercial.replayWebhookInboxEvent(...a),
}));
vi.mock("../../context/AuthContext", () => ({ useAuth: () => m.auth }));
vi.mock("../../service/platformRoleService", () => ({
  listPlatformUsers: (...a) => m.platform.listPlatformUsers(...a),
  getPlatformRole: (...a) => m.platform.getPlatformRole(...a),
  setPlatformRoles: (...a) => m.platform.setPlatformRoles(...a),
}));
vi.mock("../../service/stripeReconciliationService", () => ({
  getOnboardingStatus: (...a) => m.stripe.getOnboardingStatus(...a), startAccountLink: (...a) => m.stripe.startAccountLink(...a),
  completeAccountLinkReturn: (...a) => m.stripe.completeAccountLinkReturn(...a),
  listReconciliationMismatches: (...a) => m.stripe.listReconciliationMismatches(...a),
  getReconciliationOverview: (...a) => m.stripe.getReconciliationOverview(...a),
}));
vi.mock("../tax-governance/common", () => ({
  useLegalEntities: () => ({ entities: [{ id: 7, legal_name: "Acme Ltd", entity_code: "MAIN" }], error: null }),
}));
vi.mock("./taxComplianceService", () => Object.fromEntries(Object.keys(m.tcc).map((k) => [k, (...a) => m.tcc[k](...a)])));
vi.mock("../../service/billingService", () => ({
  governedTaxApi: Object.fromEntries(Object.keys(m.gov).map((k) => [k, (...a) => m.gov[k](...a)])),
  invoiceApi: {
    get: (...a) => m.invoice.get(...a), listItems: (...a) => m.invoice.listItems(...a), listStatusHistory: (...a) => m.invoice.listStatusHistory(...a),
    getTimeline: (...a) => m.invoice.getTimeline(...a), listCommunications: (...a) => m.invoice.listCommunications(...a),
    finalize: (...a) => m.invoice.finalize(...a), bulkSetItems: vi.fn(), create: vi.fn(),
  },
  auditApi: { list: vi.fn(() => Promise.resolve([])) },
  paymentApi: { create: vi.fn(), allocate: vi.fn() },
}));

import PlatformRolesPage from "../super-admin/PlatformRolesPage";
import StripeOnboardingPage from "../organization-admin/StripeOnboardingPage";
import PayoutReconciliationPage from "../organization-admin/PayoutReconciliationPage";
import { CertificationPage, ComplianceDashboardPage, TenantApprovalsPage } from "./TaxComplianceExtras";
import DebitNotesPage from "../billing/invoicing/debit-notes";
import DebitNoteDetailPage from "../billing/invoicing/debit-note-detail";
import GovernedTaxPanel from "../billing/tax/governed-tax-panel";
import SellerEntityPicker from "../billing/tax/seller-entity-picker";
import GstinInput from "../tax-governance/GstinInput";
import InvoiceDetailPage from "../billing/invoicing/invoice-detail";
import WebhookInboxPage from "../super-admin/WebhookInboxPage";

const wrap = (ui, path = "/") => render(<MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>);
const base = { missing: [], past_due: [], eventually_due: [], pending_verification: [], disabled_reason: null };

const NOTE = {
  id: 3, debit_note_number: "DN/2026-27/00001", invoice_id: 11, invoice_number: "INV-11", customer_id: 8, customer_name: "Globex India",
  status: "ISSUED", currency: "INR", subtotal: "100.00", tax_amount: "18.00", total_amount: "118.00", issue_date: "2026-06-15",
  reason: "Additional usage", voided_at: null, voided_reason: null,
  tax_lines: [{ component_code: "IN-CGST", rate_percent: "9", taxable_base: "100.00", tax_amount: "9.00", tax_quote_line_id: 1 },
              { component_code: "IN-SGST", rate_percent: "9", taxable_base: "100.00", tax_amount: "9.00", tax_quote_line_id: 1 }],
  tax_split: [{ component_code: "IN-CGST", label: "CGST", rate_percent: "9", tax_amount: "9.00" },
              { component_code: "IN-SGST", label: "SGST", rate_percent: "9", tax_amount: "9.00" }],
  einvoice: { state: "REGISTERED", doc_number: "DN/2026-27/00001", financial_year: "2026-27", seller_gstin_last4: "1ZV",
    irn: "b".repeat(64), ack_no: "99887766", ack_date: "2026-06-16T00:00:00Z", signed_qr: "x.y.z" },
};
const comp = (code, rate, amount) => ({ component_code: code, label: code, rate_percent: rate, tax_amount: amount, rate_source: "REGISTRY", rate_version_id: 1 });
const SUMMARY = {
  invoice_id: 11, governed: true, status: "SENT", tax_date: "2026-06-01", currency: "INR", freshness: { status: "COMMITTED" },
  engine_label: "Zoiko rule pack IN-GST", totals: { subtotal: "1000.00", discount_amount: "0.00", tax_amount: "180.00", total_amount: "1180.00" },
  lines: [{ line_number: 1, outcome: "STANDARD", components: [comp("IN-CGST", "9", "90.00"), comp("IN-SGST", "9", "90.00")] }],
  warnings: [], blocking_reasons: [], can_issue: true,
};
const REGISTERED = { state: "REGISTERED", doc_number: "INV/2026-27/0001", financial_year: "2026-27", seller_gstin_last4: "1ZV",
  irn: "a".repeat(64), ack_no: "112010000123456", ack_date: "2026-06-02T10:00:00Z", signed_qr: "eyJhbGciOi.signed.qr", last_error_code: null };
const ALL_FLAGS = ["PAYMENTS", "TAX_NATIVE", "TAX_PROVIDER", "TENANT_MANAGED", "E_INVOICE", "REPORTING"];
const scope = (myGates = []) => ({
  id: 1, title: "UK VAT B2B", state: "INVENTORY", decision: "NO_GO", blocking: { G1: "NOT RUN" },
  jurisdiction_code: "GB", scenario: "b2b", tax_route: "native", fx_policy: "none", payment_model: "connect",
  document_capability: "none", pack_version: "v1", seller_ref: "••••1234",
  flags: Object.fromEntries(ALL_FLAGS.map((f) => [f, false])), effective_flags: Object.fromEntries(ALL_FLAGS.map((f) => [f, false])),
  gates: ["G1", "G8"].map((g) => ({ gate: g, name: `Gate ${g}`, result: "NOT_RUN", can_sign: myGates.includes(g) })),
});
const approvalItem = (over) => ({
  kind: "legal_basis", id: 8, status: "PROPOSED", organization_name: "Acme Ltd", seller_entity: { legal_name: "Acme UK Ltd", country_code: "GB" },
  legal_basis: "Reverse charge, Art. 196", reference: "REF-1", valid_from: "2027-01-01", replaces_id: null,
  proposed_by: 3, proposed_at: "2026-12-01T10:00:00Z", can_decide: true, reason_if_not: null, ...over,
});

beforeEach(() => {
  [m.platform, m.stripe, m.tcc, m.gov, m.invoice, m.commercial].forEach((o) => Object.values(o).forEach((f) => f.mockReset()));
  m.user = { id: 1, platform_role: "platform_administrator", role: "org_admin" };
  m.auth = { role: "billing_admin" };
  m.platform.listPlatformUsers.mockResolvedValue({ users: [
    { id: 1, email: "admin@x.test", role: "super_admin", platform_role: "platform_administrator" },
    { id: 2, email: "sig@x.test", role: "super_admin", platform_role: "support_operator" },
  ] });
  m.platform.getPlatformRole.mockResolvedValue({ gates: [], pending_tenant_proposals: 0, other_active_tenant_tax_approvers: 0 });
  m.platform.setPlatformRoles.mockResolvedValue({ message: "Platform roles for sig@x.test set." });
  m.tcc.getEnforcementModes.mockResolvedValue({ items: [{ flag: "TAX_NATIVE", mode: "audit", source: "db" }, { flag: "PAYMENTS", mode: "enforce", source: "env" }] });
  m.tcc.listGrandfathers.mockResolvedValue({ items: [{ id: 4, scope_title: "UK VAT B2B", jurisdiction_code: "GB", flags: ["TAX_NATIVE"], status: "ACTIVE", days_left: 40, publisher_signed: false, signatory_signed: false }] });
  m.gov.invoiceSummary.mockResolvedValue(SUMMARY);
  m.gov.einvoice.mockRejectedValue(Object.assign(new Error("nf"), { status: 404 }));
  m.gov.latestOperation.mockRejectedValue(Object.assign(new Error("nf"), { status: 404 }));
  m.gov.listDebitNotes.mockResolvedValue({ items: [NOTE], next_cursor: null });
  m.gov.getDebitNote.mockResolvedValue(NOTE);
});
afterEach(() => cleanup());

describe("axe scan of the Round 2 screens (WCAG 2.2 A/AA rules jsdom can evaluate)", () => {
  it("Platform Roles (list and open role dialog)", async () => {
    const { container } = wrap(<PlatformRolesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Change platform role for sig@x.test" }));
    await screen.findByRole("checkbox", { name: /Tenant Tax Approver/ });
    await expectNoViolations(container);
    await expectNoViolations(document.body);
  });

  it("Stripe onboarding (restricted, with missing items)", async () => {
    m.stripe.getOnboardingStatus.mockResolvedValue({ state: "ONBOARDING_INCOMPLETE", ...base, missing: ["external_account"], charges_enabled: false, payouts_enabled: false });
    const { container } = render(<StripeOnboardingPage />);
    await screen.findByText("external_account");
    await expectNoViolations(container);
  });

  const payout = (over = {}) => ({ payout_id: "po_9", date: "2026-12-10T00:00:00", currency: "GBP", amount: "49.00", fees: "0.30", expected: "51.00", actual: "49.00",
    difference: "-2.00", payout_status: "paid", state: "MISMATCH", transactions: 2, reconciled_at: "2026-12-11T09:30:00",
    mismatches: [{ code: "AMOUNT_MISMATCH", payment_id: 5, billing_amount: "50.00", stripe_amount: "51.00", invoices: [{ invoice_id: 3, invoice_number: "INV-3" }] }], ...over });

  it("Payout reconciliation (mismatch table with the detail open)", async () => {
    m.stripe.getReconciliationOverview.mockResolvedValue({ state: "MISMATCHES", connected: true, checked: 1, mismatch_count: 1,
      last_checked_at: "2026-12-11T09:30:00", checked_up_to: "2026-12-10T00:00:00", payouts: [payout()] });
    const { container } = wrap(<PayoutReconciliationPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Mismatch/ }));
    await screen.findByTestId("detail-po_9");
    await expectNoViolations(container);
  });

  it("Payout reconciliation (not connected, and all match)", async () => {
    m.stripe.getReconciliationOverview.mockResolvedValue({ state: "NOT_CONNECTED", connected: false, checked: 0, mismatch_count: 0, last_checked_at: null, checked_up_to: null, payouts: [] });
    const a = wrap(<PayoutReconciliationPage />);
    await screen.findByText("Stripe isn't connected.", { exact: false });
    await expectNoViolations(a.container);
    a.unmount();
    m.stripe.getReconciliationOverview.mockResolvedValue({ state: "ALL_MATCH", connected: true, checked: 1, mismatch_count: 0, last_checked_at: "2026-12-11T09:30:00",
      checked_up_to: "2026-12-10T00:00:00", payouts: [payout({ state: "MATCHED", mismatches: [], expected: "49.00", difference: "0.00" })] });
    const b = wrap(<PayoutReconciliationPage />);
    await screen.findByText(/all match/);
    await expectNoViolations(b.container);
  });

  it("Tenant Approvals including a legal basis", async () => {
    m.user = { id: 9, platform_role: "tenant_tax_approver" };
    m.tcc.listTenantApprovals.mockResolvedValue({ items: [approvalItem()] });
    const { container } = wrap(<TenantApprovalsPage />);
    await screen.findByText("Acme Ltd");
    await expectNoViolations(container);
  });

  it("Certification & Release with enforcement modes and grandfather panels", async () => {
    m.user = { id: 2, platform_role: "tax_publisher" };
    m.tcc.listCertificationScopes.mockResolvedValue({ items: [scope(["G1"])], my_gates: ["G1"] });
    const { container } = wrap(<CertificationPage />);
    await screen.findByText("Enforcement mode per capability flag");
    await screen.findByText("Grandfathered scopes");
    await expectNoViolations(container);
  });

  it("Compliance Dashboard with the grandfathered counts", async () => {
    m.user = { id: 1, platform_role: "auditor" };
    m.tcc.getComplianceDashboard.mockResolvedValue({ totals: { pending_approvals: 1, registrations_expiring: 0, invoices_blocked: 2 }, expiry_window_days: 30,
      grandfathered: { active: 1, expiring_30_days: 0, awaiting_signature: 1, expired: 0 },
      items: [{ organization_id: 1, organization_name: "Acme", pending_approvals: 1, registrations_expiring: 0, invoices_blocked: 2 }] });
    const { container } = wrap(<ComplianceDashboardPage />);
    await screen.findByText("Acme");
    await expectNoViolations(container);
  });

  it("Debit notes list", async () => {
    const { container } = wrap(<Routes><Route path="/billing/debit-notes" element={<DebitNotesPage />} /></Routes>, "/billing/debit-notes");
    await screen.findByText("DN/2026-27/00001");
    await expectNoViolations(container);
  });

  it("Debit note detail (with the GST split and IRP facts)", async () => {
    const { container } = wrap(<Routes><Route path="/billing/debit-notes/:id" element={<DebitNoteDetailPage />} /></Routes>, "/billing/debit-notes/3");
    await screen.findByRole("heading", { name: /Debit note DN/ });
    await expectNoViolations(container);
  });

  it("Governed tax panel (GST split, IRP facts) and the create debit note dialog", async () => {
    m.gov.einvoice.mockResolvedValue(REGISTERED);
    m.gov.creditable.mockResolvedValue({ invoice_id: 11, invoice_number: "INV-11", currency: "INR", status: "SENT",
      lines: [{ invoice_item_id: 51, line_number: 1, description: "Consulting", net: "1000.00" }], credit_notes: [] });
    const { container } = wrap(<GovernedTaxPanel invoiceId={11} currency="INR" />);
    await screen.findByLabelText("CGST / SGST / IGST split");
    await screen.findByLabelText("e-Invoice (IRP)");
    await expectNoViolations(container);
    fireEvent.click(await screen.findByRole("button", { name: "Create debit note" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByLabelText("Additional net amount for line 1");
    await expectNoViolations(document.body);
  });

  it("GSTIN input (valid, invalid and empty)", async () => {
    for (const value of ["", "27AAPFU0939F1ZV", "27AAPFU0939F1Z1"]) {
      const { container, unmount } = render(<GstinInput value={value} onChange={() => {}} />);
      await expectNoViolations(container);
      unmount();
    }
  });

  it("Seller entity picker", async () => {
    const { container } = render(<SellerEntityPicker entities={[{ id: 1, legal_name: "A Ltd", country_code: "GB", is_default: true }, { id: 2, legal_name: "B Ltd", country_code: "IN" }]} value={1} onChange={() => {}} />);
    await expectNoViolations(container);
  });

  it("Invoice detail with the 202 'not issued yet' notice", async () => {
    m.invoice.get.mockResolvedValue({ id: 7, invoice_number: "INV-0007", status: "draft", customer_id: 42, currency: "USD", issue_date: "2026-01-01", due_date: "2026-01-31", subtotal: 500, tax_amount: 0, total_amount: 500, balance_due: 500, revision: 1 });
    [m.invoice.listItems, m.invoice.listStatusHistory, m.invoice.listCommunications].forEach((f) => f.mockResolvedValue([]));
    m.invoice.getTimeline.mockResolvedValue({ entries: [] });
    m.gov.invoiceSummary.mockResolvedValue({ governed: false });
    m.invoice.finalize.mockResolvedValue({ operation: { operation_id: "op_1", next_action: "waiting for the tax authority." } });
    const { container } = wrap(<Routes><Route path="/billing/invoices/:id" element={<InvoiceDetailPage />} /></Routes>, "/billing/invoices/7");
    fireEvent.click((await screen.findAllByRole("button", { name: "Finalize" }))[0]);
    fireEvent.click(await screen.findByRole("button", { name: "Issue invoice" })); // UX-002: issuing asks first
    await screen.findByText(/The invoice is not issued yet/);
    await expectNoViolations(container);
  });
});

/* ------------------------------------------------------------------------------------------------------------------
 * R2-13: one automated check per open item of docs/tax-implementation/WCAG_AUDIT.md, and one per fix made while
 * auditing the Round 2 screens. Each test fails when its fix is reverted (mutation-checked, see PROGRESS.md R2-13).
 * What these checks do NOT do is listed beside each item in WCAG_AUDIT.md: they are not a browser measurement.
 * ---------------------------------------------------------------------------------------------------------------- */

const SOURCES = import.meta.glob([
  "./*Screen.jsx", "./TaxComplianceExtras.jsx", "./shared.jsx", "../super-admin/PlatformRolesPage.jsx", "../super-admin/WebhookInboxPage.jsx",
  "../organization-admin/StripeOnboardingPage.jsx", "../organization-admin/PayoutReconciliationPage.jsx", "../organization-admin/AccountingExportPage.jsx",
  "../billing/invoicing/debit-note*.jsx", "../billing/tax/governed-*.jsx", "../billing/tax/india-statutory.jsx", "../billing/tax/seller-entity-picker.jsx",
  "../tax-governance/GstinInput.jsx",
], { query: "?raw", import: "default", eager: true });

function luminance(hex) {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
const ratio = (a, b) => { const [l1, l2] = [luminance(a), luminance(b)].sort((x, y) => y - x); return (l1 + 0.05) / (l2 + 0.05); };
// Tailwind default palette values for the text and background pairs these screens use (tokens, not rendered pixels).
const TW = { white: "#ffffff", "slate-400": "#94a3b8", "slate-500": "#64748b", "slate-600": "#475569", "slate-900": "#0f172a",
  "red-50": "#fef2f2", "red-700": "#b91c1c", "red-800": "#991b1b", "emerald-800": "#065f46", "amber-50": "#fffbeb", "amber-800": "#92400e", "amber-900": "#78350f", "green-50": "#f0fdf4", "green-800": "#166534" };

describe("open item 1 (colour contrast): token arithmetic and a source guard (not a browser measurement)", () => {
  it.each([
    ["slate-500", "white"], ["slate-400", "slate-900"], ["slate-600", "white"], ["red-700", "white"], ["red-800", "white"], ["emerald-800", "white"],
    ["amber-800", "white"], ["red-800", "red-50"], ["amber-900", "amber-50"], ["green-800", "green-50"],
  ])("%s on %s is at least 4.5:1", (fg, bg) => {
    expect(ratio(TW[fg], TW[bg])).toBeGreaterThanOrEqual(4.5);
  });

  it("no tax or Round 2 screen uses a light text token (slate/gray 300-400, red/green/emerald/amber 400-500) without a dark: variant", () => {
    expect(Object.keys(SOURCES).length).toBeGreaterThan(15);
    const bad = [];
    for (const [file, src] of Object.entries(SOURCES)) {
      const re = /(?<![\w:-])text-(?:(?:slate|gray|zinc)-(?:300|400)|(?:red|green|emerald|amber)-(?:400|500))(?![\w-])/g;
      for (const tok of src.match(re) || []) bad.push(`${file}: ${tok}`);
    }
    expect(bad).toEqual([]);
  });
});

describe("open item 2 (keyboard): operation by keyboard, focus into and back out of dialogs", () => {
  it("Certification: Sign opens by keyboard, Escape closes, focus returns to the Sign button", async () => {
    m.user = { id: 2, platform_role: "release_signatory" };
    m.tcc.listCertificationScopes.mockResolvedValue({ items: [scope(["G1"])], my_gates: ["G1"] });
    const user = userEvent.setup();
    wrap(<CertificationPage />);
    const sign = await screen.findByRole("button", { name: "Sign G1 for UK VAT B2B" });
    sign.focus();
    await user.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog");
    expect(dialog.contains(document.activeElement)).toBe(true);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.activeElement).toBe(sign);
  });

  it("Platform Roles: choosing Change role by keyboard moves focus to the role editor heading (fixed in R2-13)", async () => {
    const user = userEvent.setup();
    wrap(<PlatformRolesPage />);
    const open = await screen.findByRole("button", { name: "Change platform role for sig@x.test" });
    open.focus();
    await user.keyboard("{Enter}");
    const heading = await screen.findByRole("heading", { name: /Platform roles for sig@x.test/ });
    await waitFor(() => expect(document.activeElement).toBe(heading));
  });

  it("Platform Roles: the roles are a group of checkboxes, each reachable by Tab", async () => {
    const user = userEvent.setup();
    wrap(<PlatformRolesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Change platform role for sig@x.test" }));
    const radios = await screen.findAllByRole("checkbox");
    expect(radios.length).toBeGreaterThan(1);
    expect(screen.getByRole("group", { name: "Roles" })).toBeInTheDocument();
    radios.find((r) => r.checked).focus();
    await user.keyboard("{Tab}");
    expect(document.activeElement.getAttribute("type")).toBe("checkbox");
  });
});

describe("open item 3 (screen reader): status changes are announced from live regions", () => {
  it("Platform Roles: a saved change is announced with role=status", async () => {
    wrap(<PlatformRolesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Change platform role for sig@x.test" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Roles saved for sig@x.test");           // the toast (24 Dec 2026)
  });

  it("Stripe onboarding: the state section is a polite live region so a refreshed status is announced (fixed in R2-13)", async () => {
    m.stripe.getOnboardingStatus.mockResolvedValue({ state: "COMPLETE", ...base, charges_enabled: true, payouts_enabled: true });
    render(<StripeOnboardingPage />);
    const heading = await screen.findByRole("heading", { name: "Complete" });
    expect(heading.closest("section")).toHaveAttribute("aria-live", "polite");
  });

  it("Invoice detail: the 'not issued yet' notice is a polite status, not an error alert (fixed in R2-13)", async () => {
    m.invoice.get.mockResolvedValue({ id: 7, invoice_number: "INV-0007", status: "draft", customer_id: 42, currency: "USD", issue_date: "2026-01-01", due_date: "2026-01-31", subtotal: 500, tax_amount: 0, total_amount: 500, balance_due: 500, revision: 1 });
    [m.invoice.listItems, m.invoice.listStatusHistory, m.invoice.listCommunications].forEach((f) => f.mockResolvedValue([]));
    m.invoice.getTimeline.mockResolvedValue({ entries: [] });
    m.gov.invoiceSummary.mockResolvedValue({ governed: false });
    m.invoice.finalize.mockResolvedValue({ operation: { operation_id: "op_1", next_action: "waiting for the tax authority." } });
    wrap(<Routes><Route path="/billing/invoices/:id" element={<InvoiceDetailPage />} /></Routes>, "/billing/invoices/7");
    fireEvent.click((await screen.findAllByRole("button", { name: "Finalize" }))[0]);
    fireEvent.click(await screen.findByRole("button", { name: "Issue invoice" })); // UX-002: issuing asks first
    const notice = await screen.findByText(/The invoice is not issued yet/);
    expect(notice.closest('[role="status"]')).not.toBeNull();
    expect(notice.closest('[role="alert"]')).toBeNull();
  });

  it("Debit note dialog: the preview is announced as a status (fixed in R2-13)", async () => {
    m.gov.creditable.mockResolvedValue({ invoice_id: 11, invoice_number: "INV-11", currency: "INR", status: "SENT", lines: [{ invoice_item_id: 51, line_number: 1, description: "Consulting", net: "1000.00" }], credit_notes: [] });
    m.gov.previewDebit.mockResolvedValue({ subtotal: "100.00", tax_amount: "18.00", total_amount: "118.00", currency: "INR",
      lines: [{ invoice_item_id: 51, line_number: 1, net_amount: "100.00", components: [{ component_code: "IN-IGST", rate_percent: "18", tax_amount: "18.00" }] }] });
    wrap(<GovernedTaxPanel invoiceId={11} currency="INR" />);
    fireEvent.click(await screen.findByRole("button", { name: "Create debit note" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(await within(dialog).findByLabelText("Additional net amount for line 1"), { target: { value: "100" } });
    fireEvent.change(within(dialog).getByLabelText(/^Reason/), { target: { value: "Extra usage" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByRole("status", { name: "Debit note preview" })).toHaveTextContent(/Total/);
  });
});

describe("open item 4 (reflow): every table that scrolls sideways is a focusable, named region", () => {
  const scrollable = (name) => {
    const region = screen.getByRole("region", { name });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region.querySelector("table")).not.toBeNull();
  };
  const WEBHOOK_EVENT = { id: 1, event_id: "evt_1", event_type: "x", environment: "test", status: "failed", attempts: 1, received_at: "2026-12-01T10:00:00Z" };

  it("Webhook Inbox", async () => {
    m.commercial.getWebhookInboxSummary.mockResolvedValue({ counts: { failed: 1 } });
    m.commercial.getWebhookInboxEvents.mockResolvedValue({ items: [WEBHOOK_EVENT] });
    wrap(<WebhookInboxPage />);
    await screen.findByText("evt_1");
    scrollable("Received webhook events (scrollable)");
  });

  it("Compliance Dashboard (shared TaxTable)", async () => {
    m.user = { id: 1, platform_role: "auditor" };
    m.tcc.getComplianceDashboard.mockResolvedValue({ totals: { pending_approvals: 1, registrations_expiring: 0, invoices_blocked: 2 }, expiry_window_days: 30,
      items: [{ organization_id: 1, organization_name: "Acme", pending_approvals: 1, registrations_expiring: 0, invoices_blocked: 2 }] });
    wrap(<ComplianceDashboardPage />);
    await screen.findByText("Acme");
    scrollable("Tax compliance counts per organization (scrollable)");
  });

  it("Certification gate table", async () => {
    m.user = { id: 4, platform_role: "auditor" };
    m.tcc.listCertificationScopes.mockResolvedValue({ items: [scope([])], my_gates: [] });
    wrap(<CertificationPage />);
    await screen.findByText("UK VAT B2B");
    scrollable("Release gates for UK VAT B2B (scrollable)");
  });

  it("Platform Roles table", async () => {
    wrap(<PlatformRolesPage />);
    await screen.findByText("sig@x.test");
    scrollable("Super Admin accounts (scrollable)");
  });
});

describe("open item 5 (target size): small controls declare a minimum 24 by 24 CSS px box (class check, not a measurement)", () => {
  it("Replay buttons in the Webhook Inbox", async () => {
    m.commercial.getWebhookInboxSummary.mockResolvedValue({ counts: { failed: 1 } });
    m.commercial.getWebhookInboxEvents.mockResolvedValue({ items: [{ id: 1, event_id: "evt_1", event_type: "x", environment: "test", status: "failed", attempts: 1, received_at: "2026-12-01T10:00:00Z" }] });
    wrap(<WebhookInboxPage />);
    const replay = await screen.findByRole("button", { name: "Replay event evt_1" });
    expect(replay.className).toMatch(/min-h-6/);
    expect(replay.className).toMatch(/min-w-6/);
  });

  it("the text-style exception sign buttons in Certification (fixed in R2-13: they had no padding, about 20 px tall)", async () => {
    m.user = { id: 2, platform_role: "tax_publisher" };
    m.tcc.listCertificationScopes.mockResolvedValue({ items: [scope(["G1"])], my_gates: ["G1", "G8"] });
    wrap(<CertificationPage />);
    const exception = await screen.findByRole("button", { name: /Sign the exception for UK VAT B2B as Tax Lead/ });
    expect(exception.className).toMatch(/min-h-6/);
    expect((await screen.findByRole("button", { name: "Sign G1 for UK VAT B2B" })).className).toMatch(/py-1(\s|$)/);
  });

  it("Platform Roles checkbox rows are at least 44 px", async () => {
    wrap(<PlatformRolesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Change platform role for sig@x.test" }));
    const row = (await screen.findAllByRole("checkbox"))[0].closest("label");
    expect(row.className).toMatch(/min-h-11/);
  });
});

describe("open item 7 (error messages): an error is tied to the field it is about", () => {
  it("MFA step-up prompt: the code field is described by the error and marked invalid (fixed in R2-13)", async () => {
    const stepUp = Object.assign(new Error("MFA step-up is required"), { code: "TAX_REGISTRY_STEP_UP_REQUIRED" });
    m.platform.setPlatformRoles.mockReset();
    m.platform.setPlatformRoles.mockRejectedValueOnce(stepUp).mockRejectedValueOnce(new Error("That code is not valid. Try the next code."));
    wrap(<PlatformRolesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Change platform role for sig@x.test" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: /Auditor/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save platform roles" }));
    const mfa = await screen.findByRole("dialog", { name: /Confirm with MFA/ });
    const input = within(mfa).getByLabelText(/Authenticator code/);
    fireEvent.change(input, { target: { value: "000000" } });
    fireEvent.click(within(mfa).getByRole("button", { name: "Confirm" }));
    const alert = await within(mfa).findByText(/That code is not valid/);
    await waitFor(() => expect(input).toHaveAttribute("aria-invalid", "true"));
    const describedBy = input.getAttribute("aria-describedby");
    expect(describedBy).toBeTruthy();
    expect(document.getElementById(describedBy)).toContainElement(alert);
  });

  it("GSTIN input: the checksum message is the field's description (fixed in R2-13)", () => {
    render(<GstinInput value="27AAPFU0939F1Z1" onChange={() => {}} />);
    const input = screen.getByLabelText("GSTIN");
    expect(input).toHaveAttribute("aria-invalid", "true");
    const message = document.getElementById(input.getAttribute("aria-describedby"));
    expect(message).toHaveAttribute("role", "alert");
    expect(message.textContent.length).toBeGreaterThan(0);
  });

  it("Debit note dialog: a validation error is tied to the amount and reason fields (fixed in R2-13)", async () => {
    m.gov.creditable.mockResolvedValue({ invoice_id: 11, invoice_number: "INV-11", currency: "INR", status: "SENT", lines: [{ invoice_item_id: 51, line_number: 1, description: "Consulting", net: "1000.00" }], credit_notes: [] });
    wrap(<GovernedTaxPanel invoiceId={11} currency="INR" />);
    fireEvent.click(await screen.findByRole("button", { name: "Create debit note" }));
    const dialog = await screen.findByRole("dialog");
    const amount = await within(dialog).findByLabelText("Additional net amount for line 1");
    fireEvent.click(within(dialog).getByRole("button", { name: "Preview" }));
    const alert = await within(dialog).findByText(/Enter an amount for at least one line/);
    expect(amount).toHaveAttribute("aria-invalid", "true");
    expect(document.getElementById(amount.getAttribute("aria-describedby"))).toContainElement(alert);
    expect(within(dialog).getByLabelText(/^Reason/)).toHaveAttribute("aria-describedby", amount.getAttribute("aria-describedby"));
  });
});

describe("Round 2 screen structure fixed in R2-13", () => {
  it("Certification: the enforcement-mode and grandfather panels are named groups (an unnamed div cannot carry a label)", async () => {
    m.user = { id: 2, platform_role: "tax_publisher" };
    m.tcc.listCertificationScopes.mockResolvedValue({ items: [scope(["G1"])], my_gates: ["G1"] });
    wrap(<CertificationPage />);
    expect(await screen.findByRole("group", { name: "Enforcement mode per capability flag" })).toBeInTheDocument();
    expect(await screen.findByRole("group", { name: "Grandfathered scopes" })).toBeInTheDocument();
  });
});
