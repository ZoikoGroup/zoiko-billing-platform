import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { axe } from "../../test/a11y";

// Multi-dialog flows (reason, then MFA prompt, then retry) can pass 5 s on a
// loaded runner; give each test more room than vitest's default.
vi.setConfig({ testTimeout: 20000 });

// ZB-TAX-ARCH-001 Phase 5c PR 2: tenant T10 reports, Provider Connections
// and stuck provider transactions.

const { svc, current } = vi.hoisted(() => ({
  current: { user: null },
  svc: Object.fromEntries([
    "listPeople", "listLegalEntities", "getOvercollectionReport", "getDuplicateRowsReport", "listProviders",
    "listProviderConnections", "proposeProviderConnection", "providerConnectionAction", "decideProviderConnection",
    "withdrawProviderConnection", "setProviderCredentials", "revokeProviderCredentials", "listProviderTransactions",
    "providerTransactionAction", "requestModeChange", "decideModeChange", "withdrawModeChange", "lookupReferenceRates",
    "listJurisdictions", "getTenantEvidenceBundle", "getMfaStatus", "startMfa", "verifyMfa", "disableMfa", "listMfaUsers",
    "requestMfaReset", "approveMfaReset", "cancelMfaReset", "listShadowEnrolments", "proposeShadow", "decideShadow",
    "withdrawShadow", "endShadow", "getShadowSummary", "listShadowComparisons", "exportShadowComparisons",
    "getShadowComparison", "getOvercollectionRemediation", "getDuplicateRemediation", "listRemediationBatches",
    "proposeRemediation", "decideRemediation", "withdrawRemediation", "reverseRemediation",
    "listRetroAnalyses", "listRetroDocuments", "exportRetroDocuments",
    "listCoverage", "listActivations", "listReviewItems",
  ].map((k) => [k, vi.fn()])),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("./governanceService", () => Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])));

import TaxGovernancePage from "./TaxGovernancePage";
import { resetTenantPeopleCache } from "./common";

const page = (items, next_cursor = null) => Promise.resolve({ items, next_cursor });
const ADMIN = { id: 1, role: "org_admin", organization_id: 5 };
const BILLING = { id: 2, role: "billing_admin", organization_id: 5 };
const APPROVER = { id: 3, role: "finance_approver", organization_id: 5 };
const SECRET = "sk_live_THIS_MUST_NEVER_RENDER_4242";

const connection = (over = {}) => ({
  id: 40, seller_entity_id: 10, provider_name: "fake-provider", environment: "SANDBOX", mode: "ESTIMATE_ONLY",
  status: "APPROVED", proposed_by: 2, approved_by: 3, suspended_reason: null, resume_requested_by: null,
  credentials: { present: true, last_rotated_at: "2026-11-06T09:00:00Z", last4: "4242", store: "fernet", rotation_pending_test: false },
  health: { ok: true, checked_at: "2026-11-06T09:05:00Z", detail: null }, ...over,
});
const txn = (over = {}) => ({
  id: 70, operation: "COMMIT", state: "REVIEW_REQUIRED", provider_name: "fake-provider", invoice_id: 9,
  invoice_number: "INV-0009", review_kind: "DRIFT", review_reason: "Provider total differs by 0.01",
  last_error: "drift: total_tax", attempts: 2, age_seconds: 7200, provider_transaction_id: "txn-1",
  void_requested_by: null, owner: "billing_admin", ...over,
});

function renderAt(section) {
  return render(
    <MemoryRouter initialEntries={[`/billing/tax/governance/${section}`]}>
      <Routes><Route path="/billing/tax/governance/:section" element={<TaxGovernancePage />} /></Routes>
    </MemoryRouter>,
  );
}

let click;
beforeEach(() => {
  current.user = BILLING;
  Object.values(svc).forEach((fn) => fn.mockReset());
  svc.listPeople.mockImplementation(() => page([
    { id: 1, name: "Ana Admin", role: "ORG_ADMIN" }, { id: 2, name: "Bo Billing", role: "BILLING_ADMIN" },
    { id: 3, name: "Fay Finance", role: "FINANCE_APPROVER" }, { id: 4, name: "Gil Finance", role: "FINANCE_APPROVER" },
  ]));
  svc.listLegalEntities.mockImplementation(() => page([{ id: 10, entity_code: "MAIN", legal_name: "Acme Ltd" }]));
  svc.listProviders.mockResolvedValue({ items: [{ name: "fake-provider", environments: ["PRODUCTION", "SANDBOX"] }] });
  svc.listProviderConnections.mockImplementation(() => page([connection()]));
  svc.listProviderTransactions.mockImplementation(() => page([txn()]));
  resetTenantPeopleCache();
  click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
});
afterEach(() => { cleanup(); click.mockRestore(); delete URL.createObjectURL; delete URL.revokeObjectURL; });

// ── T10 reports ─────────────────────────────────────────────────────────

describe("T10 reports", () => {
  beforeEach(() => {
    svc.listLegalEntities.mockImplementation(() => page([{ id: 10, legal_name: "Acme Ltd", tax_regime: "LEGACY_MANUAL" }]));
    svc.getShadowSummary.mockResolvedValue({ compared: 0 });
    svc.listReviewItems.mockImplementation(() => page([]));
    svc.listRemediationBatches.mockImplementation(() => page([]));
    svc.listRetroAnalyses.mockResolvedValue({ items: [] });
    svc.getOvercollectionReport.mockImplementation((format) => (format === "csv"
      ? Promise.resolve("invoice_number,issue_date\nINV-7,2026-01-01\n")
      : Promise.resolve({ method: "Estimate = tax x discount share.",
        totals_by_currency: [{ currency: "GBP", invoice_count: 2, tax_amount: "40.00", estimated_overcollected_tax: "3.00" }],
        invoices: [
          { invoice_id: 7, invoice_number: "INV-7", issue_date: "2026-01-01", status: "SENT", currency: "GBP",
            discount_percentage: "10", document_discount: "10.00", tax_amount: "20.00", estimated_overcollected_tax: "2.00" },
          { invoice_id: 8, invoice_number: "INV-8", issue_date: "2026-01-02", status: "PAID", currency: "GBP",
            discount_percentage: "0", document_discount: "5.00", tax_amount: "20.00", estimated_overcollected_tax: "1.00" },
        ] })));
    svc.getDuplicateRowsReport.mockResolvedValue({ duplicate_rows: 1, note: "Reported only.",
      invoices: [{ invoice_id: 7, invoice_number: "INV-7", duplicate_rows: 1 }] });
  });

  it("shows invoice detail including fixed discounts, and exports CSV", async () => {
    current.user = APPROVER;
    URL.createObjectURL = vi.fn(() => "blob:csv");
    URL.revokeObjectURL = vi.fn();
    const { container } = renderAt("reports");
    expect(await screen.findByText("£5.00 (fixed)")).toBeInTheDocument();
    expect(screen.getByText("£10.00 (10%)")).toBeInTheDocument();
    expect(screen.getByText(/1 duplicate row\(s\)/)).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Export CSV" })[0]);
    await waitFor(() => expect(svc.getOvercollectionReport).toHaveBeenCalledWith("csv"));
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(await axe(container)).toHaveNoViolations();
  });

  it("tells a billing admin the reports are for admins and finance, without calling the API", async () => {
    renderAt("reports");
    expect(await screen.findByText(/available to organization admins and finance approvers/)).toBeInTheDocument();
    expect(svc.getOvercollectionReport).not.toHaveBeenCalled();
  });
});

// ── Provider Connections ────────────────────────────────────────────────

describe("provider connections", () => {
  it("proposes in safe mode by default, from the provider list, with no URL field", async () => {
    svc.proposeProviderConnection.mockResolvedValue(connection({ id: 41, status: "PROPOSED" }));
    renderAt("providers");
    fireEvent.click(await screen.findByRole("button", { name: "Propose connection" }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByRole("option", { name: "fake-provider" })).toBeInTheDocument());
    expect(within(dialog).queryByLabelText(/url|endpoint|host/i)).not.toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText(/^Seller entity/), { target: { value: "10" } });
    fireEvent.change(within(dialog).getByLabelText(/^Provider/), { target: { value: "fake-provider" } });
    expect(within(dialog).getByLabelText(/^Mode/)).toHaveValue("ESTIMATE_ONLY");
    fireEvent.click(within(dialog).getByRole("button", { name: "Propose" }));
    await waitFor(() => expect(svc.proposeProviderConnection).toHaveBeenCalledWith(
      { seller_entity_id: 10, provider_name: "fake-provider", environment: "SANDBOX", mode: "ESTIMATE_ONLY" }));
  });

  it("shows status, health, safe mode and a masked credential", async () => {
    renderAt("providers");
    expect(await screen.findByText("Safe mode: estimate only")).toBeInTheDocument();
    expect(screen.getByText("Healthy")).toBeInTheDocument();
    expect(screen.getByText(/set, ending ••••4242/)).toBeInTheDocument();
    expect(await screen.findByText("Bo Billing (Billing admin)")).toBeInTheDocument();     // a name, not an id
    expect(screen.getByText("Fay Finance (Finance approver)")).toBeInTheDocument();
  });

  it("sends a credential once and never renders it", async () => {
    svc.setProviderCredentials.mockResolvedValue(connection({ credentials: { present: true, last4: "4242", rotation_pending_test: true } }));
    svc.listProviderConnections
      .mockImplementationOnce(() => page([connection()]))
      .mockImplementation(() => page([connection({ credentials: { present: true, last4: "4242", rotation_pending_test: true } })]));
    const { container } = renderAt("providers");
    fireEvent.click(await screen.findByRole("button", { name: "Rotate credential" }));
    const dialog = await screen.findByRole("dialog");
    const input = within(dialog).getByLabelText(/API credential/);
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveAttribute("autocomplete", "off");
    fireEvent.change(input, { target: { value: SECRET } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save credential" }));
    await waitFor(() => expect(svc.setProviderCredentials).toHaveBeenCalledWith(40, SECRET));
    expect(await screen.findByText(/Rotation pending a test/)).toBeInTheDocument();
    expect(container.innerHTML).not.toContain(SECRET);
    expect(document.body.innerHTML).not.toContain(SECRET);
    for (const el of document.querySelectorAll("input")) expect(el.value).not.toBe(SECRET);
  });

  it("revokes with a reason, which suspends the connection", async () => {
    svc.revokeProviderCredentials.mockResolvedValue(connection({ status: "SUSPENDED", credentials: { present: false } }));
    renderAt("providers");
    fireEvent.click(await screen.findByRole("button", { name: "Revoke credential" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/suspended at once/)).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Key leaked" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(svc.revokeProviderCredentials).toHaveBeenCalledWith(40, "Key leaked"));
  });

  it("tests the connection", async () => {
    svc.providerConnectionAction.mockResolvedValue(connection());
    renderAt("providers");
    fireEvent.click(await screen.findByRole("button", { name: "Test connection" }));
    await waitFor(() => expect(svc.providerConnectionAction).toHaveBeenCalledWith(40, "test"));
  });

  it("two people: the proposer can't approve; a different finance approver can", async () => {
    svc.listProviderConnections.mockImplementation(() => page([connection({ status: "PROPOSED", proposed_by: 3, approved_by: null })]));
    svc.decideProviderConnection.mockResolvedValue(connection());
    current.user = APPROVER;                                      // id 3 proposed it
    renderAt("providers");
    expect(await screen.findByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getAllByText(/a different finance approver must decide it/).length).toBe(2);   // approve + reject
    cleanup();
    current.user = { id: 4, role: "finance_approver", organization_id: 5 };
    renderAt("providers");
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    {
    const why = await screen.findByRole("dialog");
    fireEvent.change(within(why).getByRole("textbox"), { target: { value: "Checked and agreed" } });
    fireEvent.click(within(why).getByRole("button", { name: "Approve" }));
    }
    await waitFor(() => expect(svc.decideProviderConnection).toHaveBeenCalledWith(40, true, { reason: "Checked and agreed" }));
  });

  it("resume: the requester can't approve their own resume", async () => {
    svc.listProviderConnections.mockImplementation(() => page([connection({ status: "SUSPENDED", suspended_reason: "Revoked",
      resume_requested_by: 3 })]));
    current.user = APPROVER;
    renderAt("providers");
    expect(await screen.findByText(/Suspended: Revoked/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve resume" })).toBeDisabled();
    expect(screen.getAllByText(/You asked to resume this connection/).length).toBeGreaterThan(0);
  });

  it("an auditor reads with no write controls", async () => {
    current.user = { id: 9, role: "auditor", organization_id: 5 };
    renderAt("providers");
    expect(await screen.findByText("fake-provider · Sandbox")).toBeInTheDocument();
    for (const name of ["Propose connection", "Test connection", "Rotate credential", "Revoke credential"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("has no axe violations", async () => {
    const { container } = renderAt("providers");
    await screen.findByText("Safe mode: estimate only");
    expect(await axe(container)).toHaveNoViolations();
  });
});

// ── stuck provider transactions ─────────────────────────────────────────

describe("provider transactions", () => {
  it("shows state, age, last error and owner; filters on review by default", async () => {
    renderAt("transactions");
    expect(await screen.findByText(/INV-0009 · Commit · fake-provider/)).toBeInTheDocument();
    expect(screen.getByText("Needs review")).toBeInTheDocument();
    expect(screen.getByText(/Age 2 h 0 min · 2 attempt\(s\) · owner: Billing admin/)).toBeInTheDocument();
    expect(screen.getByText("Last error: drift: total_tax")).toBeInTheDocument();
    expect(svc.listProviderTransactions.mock.calls[0][0]).toMatchObject({ state: "REVIEW_REQUIRED" });
  });

  it("checks the provider's state without changing anything", async () => {
    svc.providerTransactionAction.mockResolvedValue({ transaction: txn(), provider: { available: true,
      provider: { state: "COMMITTED", transaction_id: "txn-1", total_tax: "20.01", currency: "GBP" } } });
    renderAt("transactions");
    fireEvent.click(await screen.findByRole("button", { name: "Check provider state" }));
    expect(await screen.findByText(/Provider holds:/)).toHaveTextContent("Committed");
    expect(svc.providerTransactionAction).toHaveBeenCalledWith(70, "check-state");
    expect(svc.listProviderTransactions).toHaveBeenCalledTimes(1);               // nothing reloaded or changed
  });

  it("only offers retry for rows that failed on our side", async () => {
    renderAt("transactions");
    expect(await screen.findByRole("button", { name: "Retry local finalize" })).toBeDisabled();
    expect(screen.getByText(/failed on our side, or whose outcome is unresolved/)).toBeInTheDocument();
  });

  it("void needs two people: request, then a different finance approver", async () => {
    svc.providerTransactionAction.mockResolvedValue(txn({ void_requested_by: 2, owner: "finance_approver" }));
    renderAt("transactions");
    fireEvent.click(await screen.findByRole("button", { name: "Void remote" }));
    await waitFor(() => expect(svc.providerTransactionAction).toHaveBeenCalledWith(70, "void-request"));
    cleanup();
    svc.listProviderTransactions.mockImplementation(() => page([txn({ void_requested_by: 3, owner: "finance_approver" })]));
    current.user = APPROVER;                                      // id 3 requested it
    renderAt("transactions");
    expect(await screen.findByRole("button", { name: "Approve void" })).toBeDisabled();
    cleanup();
    current.user = { id: 4, role: "finance_approver", organization_id: 5 };
    renderAt("transactions");
    expect(await screen.findByText(/owner: Finance approver/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve void" }));
    await waitFor(() => expect(svc.providerTransactionAction).toHaveBeenCalledWith(70, "void-approve", {}));
  });

  it("is closed to platform staff (T13)", () => {
    current.user = { id: 1, role: "super_admin", platform_role: "tax_publisher" };
    renderAt("transactions");
    expect(screen.getByRole("alert")).toHaveTextContent("No access to tax governance");
    expect(svc.listProviderTransactions).not.toHaveBeenCalled();
  });

  it("has no axe violations", async () => {
    const { container } = renderAt("transactions");
    await screen.findByText(/INV-0009/);
    expect(await axe(container)).toHaveNoViolations();
  });
});

// ── Phase 5c PR 3: mode change (safe mode <-> commit) ───────────────────

const STEP_UP = Object.assign(new Error("MFA step-up is required"), { code: "TAX_REGISTRY_STEP_UP_REQUIRED" });

describe("connection mode change", () => {
  it("a billing admin proposes safe mode with a reason, on the same connection", async () => {
    svc.requestModeChange.mockResolvedValue(connection({ mode_change: { to: "ESTIMATE_ONLY", requested_by: 2, reason: "pause" } }));
    svc.listProviderConnections.mockImplementation(() => page([connection({ mode: "COMMIT" })]));
    renderAt("providers");
    fireEvent.click(await screen.findByRole("button", { name: "Propose safe mode" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Pilot pause" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Propose" }));
    await waitFor(() => expect(svc.requestModeChange).toHaveBeenCalledWith(40, "ESTIMATE_ONLY", "Pilot pause"));
  });

  it("go-live needs a passing test with the current credential", async () => {
    svc.listProviderConnections.mockImplementation(() => page([connection({
      health: { ok: true, checked_at: "2026-11-06T08:00:00Z" },
      credentials: { present: true, last4: "4242", last_rotated_at: "2026-11-06T09:00:00Z", rotation_pending_test: false },
    })]));
    renderAt("providers");
    const golive = await screen.findByRole("button", { name: "Propose go-live (commit)" });
    expect(golive).toBeDisabled();
    expect(screen.getByText(/Run Test connection with the current credential first/)).toBeInTheDocument();
    cleanup();
    svc.listProviderConnections.mockImplementation(() => page([connection()]));       // tested after rotation
    renderAt("providers");
    expect(await screen.findByRole("button", { name: "Propose go-live (commit)" })).toBeEnabled();
  });

  it("the requester can't approve; a different finance approver approves with step-up and one retry", async () => {
    const pending = connection({ mode_change: { to: "COMMIT", requested_by: 3, reason: "go live", requested_at: "2026-11-06T10:00:00Z" } });
    svc.listProviderConnections.mockImplementation(() => page([pending]));
    current.user = APPROVER;                                         // id 3 requested it
    renderAt("providers");
    expect(await screen.findByText(/Change to commit \(issue invoices\) requested by Fay Finance/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve mode change" })).toBeDisabled();
    cleanup();
    current.user = { id: 4, role: "finance_approver", organization_id: 5 };
    svc.decideModeChange.mockRejectedValueOnce(STEP_UP).mockResolvedValueOnce(connection({ mode: "COMMIT" }));
    renderAt("providers");
    fireEvent.click(await screen.findByRole("button", { name: "Approve mode change" }));
    const mfa = await screen.findByRole("dialog", { name: /Confirm with MFA/ }, { timeout: 5000 });
    fireEvent.change(within(mfa).getByLabelText(/Authenticator code/), { target: { value: "123456" } });
    fireEvent.click(within(mfa).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(svc.decideModeChange).toHaveBeenCalledTimes(2), { timeout: 5000 });
    expect(svc.decideModeChange.mock.calls[0]).toEqual([40, true, {}]);
    expect(svc.decideModeChange.mock.calls[1]).toEqual([40, true, { code: "123456" }]);
  });

  it("an auditor sees the pending change but no mode controls", async () => {
    current.user = { id: 9, role: "auditor", organization_id: 5 };
    svc.listProviderConnections.mockImplementation(() => page([connection({ mode_change: { to: "COMMIT", requested_by: 2 } })]));
    renderAt("providers");
    expect(await screen.findByText(/requested by Bo Billing/)).toBeInTheDocument();
    for (const name of ["Propose safe mode", "Approve mode change", "Reject mode change", "Withdraw mode change"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });
});

// ── T9 reference rates ──────────────────────────────────────────────────

describe("T9 reference rates", () => {
  beforeEach(() => {
    svc.listJurisdictions.mockImplementation(() => page([
      { id: 1, code: "GB", name: "United Kingdom", billing_clearance: "Cleared for billing in published markets" },
      { id: 2, code: "FR", name: "France", billing_clearance: "Not cleared for billing" },
      { id: 3, code: "NZ", name: "New Zealand", billing_clearance: "Research only: not cleared for billing" }]));
    svc.listCoverage.mockImplementation(() => page([{ jurisdiction_code: "GB", tax_type: "VAT", transaction_class: "B2B_SERVICES",
      mode: "NATIVE_RULEPACK_APPROVED", state: "SUPPORTED" }]));
    svc.listLegalEntities.mockImplementation(() => page([{ id: 10, legal_name: "Acme Ltd", is_default: true }]));
    svc.listActivations.mockImplementation(() => page([{ id: 4, jurisdiction_id: 1, status: "APPROVED", mode: "NATIVE_RULEPACK_APPROVED",
      effective_from: "2025-01-01", effective_to: null }]));
  });

  it("shows published rates with their source", async () => {
    svc.lookupReferenceRates.mockResolvedValue({ jurisdiction: { id: 1, code: "GB", name: "United Kingdom" }, as_of: "2026-11-06",
      coverage: "APPROVED_REFERENCE_RATES", disclaimer: "Reference only; not an amount owed.",
      items: [{ id: 5, component_code: "GB-VAT", tax_type: "VAT", tax_code: "standard", product_scope: "GENERAL", rate_percent: "20",
        valid_from: "2011-01-04", valid_to: null, status: "ACTIVE",
        source: { authority: "HM Revenue & Customs", title: "VAT rates", permanent_url: "https://www.gov.uk/vat-rates",
          citation: "HMRC", reviewed_by: "Mara Maker", reviewed_at: "2026-11-01T10:00:00Z" } }] });
    const { container } = renderAt("rates");
    await waitFor(() => expect(screen.getByRole("option", { name: "GB — United Kingdom" })).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText(/^Jurisdiction/), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "Look up" }));
    expect(await screen.findByText("20%")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "VAT rates" })).toHaveAttribute("href", "https://www.gov.uk/vat-rates");
    expect(svc.lookupReferenceRates).toHaveBeenCalledWith({ jurisdiction_id: 1, as_of: undefined });
    expect(screen.getByText("Reference only")).toBeInTheDocument();                                  // badge per rate
    expect(screen.getByText("HM Revenue & Customs")).toBeInTheDocument();
    expect(screen.getByText("Reviewed by Zoiko Tax Review on 2026-11-01")).toBeInTheDocument();
    expect(screen.queryByText(/Mara Maker/)).not.toBeInTheDocument();                                // no person's name (B)
    expect(await screen.findByText("Zoiko calculates this market (native rule pack)")).toBeInTheDocument();
    expect(await screen.findByText("Activated (Native rule pack approved)")).toBeInTheDocument();
    expect(screen.queryByText(/Cleared for billing/)).not.toBeInTheDocument();                       // (A) never shown
    expect(await axe(container)).toHaveNoViolations();
  });

  it("separates Zoiko support from the entity's activation (research only, not activated)", async () => {
    svc.lookupReferenceRates.mockResolvedValue({ jurisdiction: { id: 3, code: "NZ", name: "New Zealand" }, as_of: "2026-11-06",
      coverage: "NO_APPROVED_RATE", disclaimer: "Reference only.", items: [] });
    renderAt("rates");
    await waitFor(() => expect(screen.getByRole("option", { name: "NZ — New Zealand" })).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText(/^Jurisdiction/), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Look up" }));
    expect(await screen.findByText("Research only")).toBeInTheDocument();
    expect(await screen.findByText("Not activated")).toBeInTheDocument();
    expect(screen.getByText("Reference only.")).toBeInTheDocument();                                  // disclaimer kept
  });

  it("says a missing rate is not 0%", async () => {
    svc.lookupReferenceRates.mockResolvedValue({ jurisdiction: { id: 2, code: "FR", name: "France" }, as_of: "2026-11-06",
      coverage: "NO_APPROVED_RATE", disclaimer: "Reference only.", items: [] });
    renderAt("rates");
    await waitFor(() => expect(screen.getByRole("option", { name: "FR — France" })).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText(/^Jurisdiction/), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Look up" }));
    expect(await screen.findByText(/no approved rate. This is not 0%/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(await screen.findByText("Reference only")).toBeInTheDocument();                           // FR: no market
  });
});

// ── Phase 5d PR 2: tenant MFA step-up ───────────────────────────────────

const ENROL = Object.assign(new Error("Enrol MFA to approve"), { code: "TAX_MFA_ENROLMENT_REQUIRED" });

describe("tenant MFA", () => {
  it("an approver without MFA sees 'enrol MFA to approve' with a link, not a generic error", async () => {
    svc.listProviderTransactions.mockImplementation(() => page([txn({ void_requested_by: 2, owner: "finance_approver" })]));
    svc.providerTransactionAction.mockRejectedValue(ENROL);
    current.user = APPROVER;
    renderAt("transactions");
    fireEvent.click(await screen.findByRole("button", { name: "Approve void" }));
    expect(await screen.findByText(/Enrol MFA to approve/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set up MFA" })).toHaveAttribute("href", "/billing/tax/governance/mfa");
  });

  it("void approval prompts for a code and retries once", async () => {
    svc.listProviderTransactions.mockImplementation(() => page([txn({ void_requested_by: 2, owner: "finance_approver" })]));
    svc.providerTransactionAction.mockRejectedValueOnce(STEP_UP).mockResolvedValueOnce(txn({ state: "VOIDED", owner: null }));
    current.user = APPROVER;
    renderAt("transactions");
    fireEvent.click(await screen.findByRole("button", { name: "Approve void" }));
    const mfa = await screen.findByRole("dialog", { name: /Confirm with MFA/ }, { timeout: 5000 });
    fireEvent.change(within(mfa).getByLabelText(/Authenticator code/), { target: { value: "654321" } });
    fireEvent.click(within(mfa).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(svc.providerTransactionAction).toHaveBeenCalledTimes(2), { timeout: 5000 });
    expect(svc.providerTransactionAction.mock.calls[1]).toEqual([70, "void-approve", { code: "654321" }]);
  });

  it("enrols: key and link, a code, then recovery codes shown once", async () => {
    svc.getMfaStatus.mockResolvedValueOnce({ enrolled: false, tax_tenant_step_up_required: true })
      .mockResolvedValue({ enrolled: true, tax_tenant_step_up_required: true });
    svc.startMfa.mockResolvedValue({ secret: "JBSWY3DPEHPK3PXP", otpauth_url: "otpauth://totp/Zoiko:fay?secret=JBSWY3DPEHPK3PXP" });
    svc.verifyMfa.mockResolvedValue({ recovery_codes: ["aaaa111111", "bbbb222222"] });
    current.user = APPROVER;
    const { container } = renderAt("mfa");
    expect(await screen.findByText("MFA not set up")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up MFA" }));
    expect(await screen.findByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Code from the app/), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Turn on MFA" }));
    await waitFor(() => expect(svc.verifyMfa).toHaveBeenCalledWith("123456"));
    expect(await screen.findByRole("list", { name: "Recovery codes" })).toHaveTextContent("aaaa111111");
    expect(screen.queryByText("JBSWY3DPEHPK3PXP")).not.toBeInTheDocument();          // the key is gone once enrolled
    expect(await axe(container)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "I've saved them" }));
    expect(await screen.findByText("MFA on")).toBeInTheDocument();
    expect(screen.queryByText("aaaa111111")).not.toBeInTheDocument();
  });

  it("an org admin sees who is enrolled; a reset needs a second admin and never their own", async () => {
    svc.getMfaStatus.mockResolvedValue({ enrolled: true, tax_tenant_step_up_required: true });
    svc.listMfaUsers.mockResolvedValue({ items: [
      { user_id: 1, name: "Ana Admin", role: "ORG_ADMIN", enrolled: true, reset_requested_by: null },
      { user_id: 3, name: "Fay Finance", role: "FINANCE_APPROVER", enrolled: true, reset_requested_by: 1,
        reset_requested_at: "2026-11-06T10:00:00Z" },
      { user_id: 4, name: "Gil Finance", role: "FINANCE_APPROVER", enrolled: false, reset_requested_by: null },
    ] });
    current.user = ADMIN;                                            // id 1
    const { container } = renderAt("mfa");
    expect(await screen.findByText("Gil Finance (Finance approver)")).toBeInTheDocument();
    expect(screen.getAllByText("MFA not set up").length).toBe(1);
    expect(screen.getByRole("button", { name: "Request MFA reset" })).toBeDisabled();   // own row (Ana)
    expect(screen.getByText(/can't reset your own MFA/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve MFA reset" })).toBeDisabled();   // Ana requested Fay's
    expect(screen.getByText(/You requested this reset/)).toBeInTheDocument();
    expect(svc.listMfaUsers).toHaveBeenCalled();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("only org admins see the enrolment list", async () => {
    svc.getMfaStatus.mockResolvedValue({ enrolled: false, tax_tenant_step_up_required: true });
    current.user = BILLING;
    renderAt("mfa");
    expect(await screen.findByRole("button", { name: "Set up MFA" })).toBeInTheDocument();
    expect(svc.listMfaUsers).not.toHaveBeenCalled();
  });
});

// ── Phase 5d-F: MFA hardening ───────────────────────────────────────────

describe("MFA hardening", () => {
  it("turning MFA off needs the password and a current code", async () => {
    svc.getMfaStatus.mockResolvedValue({ enrolled: true, tax_tenant_step_up_required: true, tax_step_up_usable_at: null });
    svc.disableMfa.mockResolvedValue({ message: "ok" });
    current.user = APPROVER;
    renderAt("mfa");
    fireEvent.click(await screen.findByRole("button", { name: "Turn off MFA" }));
    fireEvent.change(screen.getByLabelText(/Your current password/), { target: { value: "pw" } });
    const turnOff = screen.getByRole("button", { name: "Turn off" });
    expect(turnOff).toBeDisabled();                                               // no factor yet
    fireEvent.change(screen.getByLabelText(/Code from your app, or a recovery code/), { target: { value: "123456" } });
    fireEvent.click(turnOff);
    await waitFor(() => expect(svc.disableMfa).toHaveBeenCalledWith("pw", "123456"));
  });

  it("says when a new factor becomes usable for approvals", async () => {
    svc.getMfaStatus.mockResolvedValue({ enrolled: true, tax_tenant_step_up_required: true,
      tax_step_up_usable_at: "2026-11-07T10:00:00Z", tax_step_up_new_factor_delay_hours: 24 });
    current.user = APPROVER;
    renderAt("mfa");
    expect(await screen.findByText(/New MFA can approve tax changes from/)).toHaveTextContent("24 hours after setup");
  });

  it("shows the cooling-off refusal with its time, not a generic error", async () => {
    svc.listProviderTransactions.mockImplementation(() => page([txn({ void_requested_by: 2, owner: "finance_approver" })]));
    svc.providerTransactionAction.mockRejectedValue(Object.assign(
      new Error("Your MFA was set up recently. For safety it can approve tax changes from 2026-11-07 10:00 UTC (24 hours after setup)."),
      { code: "TAX_MFA_FACTOR_COOLING_OFF" }));
    current.user = APPROVER;
    renderAt("transactions");
    fireEvent.click(await screen.findByRole("button", { name: "Approve void" }));
    expect(await screen.findByText(/can approve tax changes from 2026-11-07 10:00 UTC/)).toBeInTheDocument();
  });
});

// ── Phase 7 PR 1: shadow compare ────────────────────────────────────────

describe("shadow compare (tenant)", () => {
  const enrolment = (over = {}) => ({ id: 5, seller_entity_id: 10, state: "ACTIVE", status: "APPROVED", reason: "rehearse",
    proposed_by: 1, approved_by: 3, started_at: "2026-11-01T09:00:00Z",
    exit_signal: { ready: false, advisory: true, message: "1 of 50 invoices, 6 of 30 days, 0 unexplained." }, ...over });
  beforeEach(() => {
    svc.listShadowEnrolments.mockImplementation(() => page([enrolment()]));
    svc.getShadowSummary.mockResolvedValue({ compared: 4, match_rate: 0.75, unexplained: 0,
      by_outcome: { MATCH: 3, DIFFERENT: 1 }, differences_by_cause: { RATE_DIFFERENT: 1 },
      would_have_been_blocked: { REQUIRED_FACTS_MISSING: 2 } });
    svc.listShadowComparisons.mockImplementation(() => page([{ id: 70, invoice_number: "INV-7", issue_date: "2026-11-02",
      outcome: "DIFFERENT", cause: "RATE_DIFFERENT", reason: "A line's legacy rate differs.", legacy_tax: "5.00",
      shadow_tax: "20.00", tax_difference: "15.00", currency: "GBP" }]));
    svc.getShadowComparison.mockResolvedValue({ id: 70, invoice_number: "INV-7", lines: { lines: [{ line_number: 1,
      legacy_rate: "5", shadow_rate: "20", legacy_tax: "5.00", shadow_tax: "20.00", difference: "15.00",
      components: [{ component_code: "GB-VAT", label: "UK VAT", rate_percent: "20", tax: "20.00" }] }] } });
  });

  it("shows the match rate, causes, would-be blocks, the advisory exit signal and drill-down", async () => {
    const { container } = renderAt("shadow");
    expect(await screen.findByText("75%")).toBeInTheDocument();
    expect(screen.getByText("Different rate: 1")).toBeInTheDocument();
    expect(screen.getByText("Required facts missing: 2")).toBeInTheDocument();
    expect(await screen.findByText(/1 of 50 invoices, 6 of 30 days/)).toBeInTheDocument();
    expect(screen.getByText("Exit threshold not met yet")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Show lines" }));
    expect(await screen.findByText(/UK VAT 20%: 20.00/)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("exports CSV", async () => {
    URL.createObjectURL = vi.fn(() => "blob:csv");
    URL.revokeObjectURL = vi.fn();
    svc.exportShadowComparisons.mockResolvedValue("invoice_number\nINV-7\n");
    renderAt("shadow");
    fireEvent.click(await screen.findByRole("button", { name: "Export CSV" }));
    await waitFor(() => expect(svc.exportShadowComparisons).toHaveBeenCalled());
    await waitFor(() => expect(click).toHaveBeenCalled());
  });

  it("an org admin proposes for the chosen entity; a different approver approves", async () => {
    svc.listShadowEnrolments.mockImplementation(() => page([]));
    svc.proposeShadow.mockResolvedValue(enrolment({ state: "PROPOSED", status: "PROPOSED" }));
    current.user = ADMIN;
    renderAt("shadow");
    await waitFor(() => expect(screen.getByRole("option", { name: "MAIN — Acme Ltd" })).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText(/^Seller entity/), { target: { value: "10" } });
    fireEvent.click(await screen.findByRole("button", { name: "Propose shadowing this entity" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Rehearse UK" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Propose" }));
    await waitFor(() => expect(svc.proposeShadow).toHaveBeenCalledWith({ seller_entity_id: 10, reason: "Rehearse UK" }));
    cleanup();
    svc.listShadowEnrolments.mockImplementation(() => page([enrolment({ state: "PROPOSED", status: "PROPOSED", exit_signal: null })]));
    svc.decideShadow.mockResolvedValue(enrolment());
    current.user = APPROVER;
    renderAt("shadow");
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    {
    const why = await screen.findByRole("dialog");
    fireEvent.change(within(why).getByRole("textbox"), { target: { value: "Checked and agreed" } });
    fireEvent.click(within(why).getByRole("button", { name: "Approve" }));
    }
    await waitFor(() => expect(svc.decideShadow).toHaveBeenCalledWith(5, true, { reason: "Checked and agreed" }));
  });

  it("an auditor reads without propose or end controls", async () => {
    current.user = { id: 9, role: "auditor", organization_id: 5 };
    renderAt("shadow");
    expect(await screen.findByText("75%")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "End shadowing" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Propose shadowing/ })).not.toBeInTheDocument();
  });
});

// ── Phase 7 PR 4: remediation ───────────────────────────────────────────

describe("remediation", () => {
  const over = (enabled) => ({ enabled, max_batch: 25, method: "m", note: "Preview only.",
    invoices: [{ invoice_id: 7, invoice_number: "R-7", currency: "GBP", tax_amount: "20.00", credit_note_amount: "2.00",
      already_remediated_in_batch: null }, { invoice_id: 8, invoice_number: "R-8", currency: "GBP", tax_amount: "20.00",
      credit_note_amount: "2.00", already_remediated_in_batch: 3 }] });
  const dups = (enabled) => ({ enabled, max_batch: 25, note: "Preview only.", invoices: [{ invoice_id: 9,
    invoice_number: "R-9", rows_to_remove: [{ id: 91 }], rows_flagged_not_identical: [{ id: 92 }],
    tax_rows_total_before: "40.00", tax_rows_total_after: "20.00", already_remediated_in_batch: null }] });
  beforeEach(() => {
    svc.getOvercollectionRemediation.mockResolvedValue(over(false));
    svc.getDuplicateRemediation.mockResolvedValue(dups(false));
    svc.listRemediationBatches.mockImplementation(() => page([]));
  });

  it("is a preview that says it is turned off until the product owner decides", async () => {
    current.user = ADMIN;
    const { container } = renderAt("remediation");
    expect((await screen.findAllByText(/credit 2.00 GBP/)).length).toBe(2);
    expect(screen.getAllByText(/turned off for your organization until our product owner decides/)).toHaveLength(2);
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.getByText(/1 to remove · 1 not identical \(kept\) · rows total 40.00 → 20.00; invoice unchanged/)).toBeInTheDocument();
    expect(screen.getByText(/waits on a product decision/)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("when enabled, an org admin selects invoices and proposes; remediated ones can't be selected", async () => {
    svc.getOvercollectionRemediation.mockResolvedValue(over(true));
    svc.proposeRemediation.mockResolvedValue({ id: 4 });
    current.user = ADMIN;
    renderAt("remediation");
    fireEvent.click(await screen.findByRole("checkbox", { name: "Select R-7" }));
    expect(screen.queryByRole("checkbox", { name: "Select R-8" })).not.toBeInTheDocument();
    expect(screen.getByText("Already remediated")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Propose batch \(1 of at most 25\)/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Refund over-collected tax" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Propose" }));
    await waitFor(() => expect(svc.proposeRemediation).toHaveBeenCalledWith("OVERCOLLECTION_CREDIT", [7], "Refund over-collected tax"));
  });

  it("a different finance approver approves; executed duplicate batches can be reversed", async () => {
    svc.listRemediationBatches.mockImplementation(() => page([
      { id: 4, kind: "OVERCOLLECTION_CREDIT", state: "PROPOSED", status: "PROPOSED", invoice_ids: [7], reason: "refund",
        proposed_by: 1 },
      { id: 5, kind: "DUPLICATE_ROWS", state: "EXECUTED", status: "APPROVED", invoice_ids: [9], reason: "dups", proposed_by: 1,
        approved_by: 3, approved_at: "2026-11-10T09:00:00Z", evidence_sha256: "ab".repeat(32),
        result: { rows_removed: [91], rows_flagged_not_identical: [92] } },
    ]));
    svc.decideRemediation.mockResolvedValue({ id: 4 });
    current.user = APPROVER;
    renderAt("remediation");
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    {
    const why = await screen.findByRole("dialog");
    fireEvent.change(within(why).getByRole("textbox"), { target: { value: "Checked and agreed" } });
    fireEvent.click(within(why).getByRole("button", { name: "Approve" }));
    }
    await waitFor(() => expect(svc.decideRemediation).toHaveBeenCalledWith(4, true, { reason: "Checked and agreed" }));
    expect(screen.getByText(/1 row\(s\) removed and archived · 1 not identical, left alone/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reverse from archive" })).not.toBeInTheDocument();   // finance can't
    cleanup();
    svc.reverseRemediation.mockResolvedValue({ id: 5 });
    current.user = ADMIN;
    renderAt("remediation");
    fireEvent.click(await screen.findByRole("button", { name: "Reverse from archive" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Auditor request" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Reverse" }));
    await waitFor(() => expect(svc.reverseRemediation).toHaveBeenCalledWith(5, "Auditor request"));
  });

  it("is closed to other tenant roles", async () => {
    current.user = BILLING;
    renderAt("remediation");
    expect(await screen.findByText(/for organization admins and finance approvers/)).toBeInTheDocument();
    expect(svc.getOvercollectionRemediation).not.toHaveBeenCalled();
  });
});


// ── Phase 8 PR 4: retroactive analysis (this organization only) ─────────

describe("retroactive analysis", () => {
  const analysis = { id: 3, trigger_kind: "rate", basis_label: "Comparison against the rate now in force for the tax date",
                     range_from: "2011-01-04", range_to: "2026-11-10", status: "DONE", finished_at: "2026-11-10T10:00:00Z", documents: 2,
                     by_status: { COMPARED: 1, MANUAL_REVIEW_REQUIRED: 1 }, per_currency: { GBP: { net: "2.00", over: "2.00", under: "0" } } };
  const docs = [
    { id: 1, analysis_id: 3, invoice_id: 77, status: "COMPARED", direction: "OVER", currency: "GBP", original_tax: "20.00",
      comparison_tax: "18.00", difference: "2.00", superseded_by: 5, basis_label: analysis.basis_label,
      lines: [{ line_number: 1, original: { outcome: "STANDARD", rate: "20.000000", tax: "20.00" },
                comparison: { outcome: "STANDARD", rate: "18", tax: "18.00" } }],
      remediation_preview: { kind: "tax-only credit (preview)", amount: "2.00", drafts: "Draft credit notes arrive with PR 4b (governed tax-only credit); this is a preview." } },
    { id: 2, analysis_id: 3, invoice_id: 78, status: "MANUAL_REVIEW_REQUIRED", reason: "commit-time value unknown: seller country",
      difference: null, basis_label: analysis.basis_label, lines: null },
  ];

  it("shows the organization's own comparisons, superseded marks and the preview-only remediation", async () => {
    svc.listRetroAnalyses.mockResolvedValue({ items: [analysis], remediation_enabled: false,
                                              under_collection: "Report only: no debit notes or extra charges." });
    svc.listRetroDocuments.mockImplementation(() => page(docs));
    current.user = APPROVER;
    const { container } = renderAt("retro");
    expect(await screen.findByText(/Analysis #3: Rate/)).toBeInTheDocument();
    expect(screen.getByText(/Corrections are a preview only for now/)).toBeInTheDocument();
    expect(screen.getByText(/GBP/).closest("li")).toHaveTextContent("net 2.00, over-collected 2.00");
    fireEvent.click(screen.getByRole("button", { name: "Show documents" }));
    expect(await screen.findByText("Invoice #77")).toBeInTheDocument();
    expect(screen.getByText(/Tax charged 20.00 GBP; comparison 18.00; over-collected 2.00/)).toBeInTheDocument();
    expect(screen.getByText("Superseded by analysis #5.")).toBeInTheDocument();
    expect(screen.getByText(/Proposed tax-only credit \(preview\): 2.00 GBP. Draft credit notes arrive with PR 4b/)).toBeInTheDocument();
    expect(screen.getByText(/commit-time value unknown: seller country/)).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Original and comparison per line" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    svc.exportRetroDocuments.mockResolvedValue("invoice_id,status\n77,COMPARED\n");
    fireEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    await waitFor(() => expect(svc.exportRetroDocuments).toHaveBeenCalledWith(3));
  });

  it("is closed to other tenant roles", async () => {
    current.user = BILLING;
    renderAt("retro");
    expect(await screen.findByText(/Retroactive analysis is for organization admins and finance approvers/)).toBeInTheDocument();
    expect(svc.listRetroAnalyses).not.toHaveBeenCalled();
  });
});


// ── Phase 8 PR 6: the Reports hub ───────────────────────────────────────

describe("reports hub", () => {
  const governedAndLegacy = [{ id: 10, legal_name: "Acme Ltd", tax_regime: "LEGACY_MANUAL" },
                             { id: 11, legal_name: "Acme Governed", tax_regime: "GOVERNED" }];
  const anomalies = [
    { id: 1, kind: "TAX_SNAPSHOT_MISMATCH", status: "OPEN", detail: "a", subject_type: "Invoice", subject_id: 7 },
    { id: 2, kind: "CREDIT_EXCEEDS_ORIGINAL", status: "OPEN", detail: "b", subject_type: "Invoice", subject_id: 8 },
    { id: 3, kind: "TAX_SNAPSHOT_MISMATCH", status: "OPEN", detail: "c", subject_type: "Invoice", subject_id: 9 },
  ];
  beforeEach(() => {
    current.user = ADMIN;
    svc.listLegalEntities.mockImplementation(() => page(governedAndLegacy));
    svc.getOvercollectionReport.mockResolvedValue({ method: "m", totals_by_currency: [
      { currency: "JPY", invoice_count: 1, tax_amount: "1000", estimated_overcollected_tax: "100" },
      { currency: "KWD", invoice_count: 1, tax_amount: "12.345", estimated_overcollected_tax: "1.234" }], invoices: [] });
    svc.getDuplicateRowsReport.mockResolvedValue({ duplicate_rows: 0, note: "", invoices: [] });
    svc.getShadowSummary.mockResolvedValue({ compared: 40, match_rate: 0.95, would_have_been_blocked: 1, unexplained: 0,
      differences_by_cause: { RATE: 2 } });
    svc.listReviewItems.mockImplementation(({ kinds }) => page(kinds ? anomalies.filter((i) => kinds.includes(i.kind)) : anomalies));
    svc.listRemediationBatches.mockImplementation(() => page([{ id: 4, state: "EXECUTED" }, { id: 5, state: "PROPOSED" }]));
    svc.listRetroAnalyses.mockResolvedValue({ items: [{ id: 3, trigger_kind: "rate", documents: 2,
      per_currency: { JPY: { net: "100", over: "100", under: "0" } } }] });
  });

  it("shows every card with minor-unit amounts and links to each screen", async () => {
    const { container } = renderAt("reports");
    expect(await screen.findByText("JP¥1,000")).toBeInTheDocument();                                 // JPY: 0 decimals
    expect(screen.getByText("KWD 12.345")).toBeInTheDocument();                                      // KWD: 3 decimals
    expect(await screen.findByText(/40 invoice\(s\) compared; match rate 95%/)).toBeInTheDocument();
    expect(await screen.findByText(/3 open finding\(s\): 2 tax snapshot mismatch, 1 credit exceeds original/)).toBeInTheDocument();
    expect(await screen.findByText(/1 executed, 1 proposed batch/)).toBeInTheDocument();
    expect(await screen.findByText(/JPY: over-collected JP¥100, under-collected JP¥0/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open shadow compare" })).toHaveAttribute("href", "/billing/tax/governance/shadow");
    expect(screen.getByRole("link", { name: "Open remediation" })).toHaveAttribute("href", "/billing/tax/governance/remediation");
    expect(screen.getByRole("link", { name: "Open retroactive analysis" })).toHaveAttribute("href", "/billing/tax/governance/retro");
    expect(screen.getByRole("link", { name: "Open in review items" })).toHaveAttribute("href", "/billing/tax/governance/review?kind=anomalies");
    expect(svc.listReviewItems).toHaveBeenCalledWith(expect.objectContaining({ kinds: ["TAX_SNAPSHOT_MISMATCH", "CREDIT_EXCEEDS_ORIGINAL"] }));
    expect(await axe(container)).toHaveNoViolations();
  });

  it("anomaly counts equal what Review items shows for the same filter", async () => {
    renderAt("reports");
    expect(await screen.findByText(/3 open finding\(s\)/)).toBeInTheDocument();
    cleanup();
    window.history.pushState({}, "", "/billing/tax/governance/review?kind=anomalies");
    renderAt("review");
    expect(await screen.findByRole("checkbox", { name: /Only anomaly findings/ })).toBeChecked();
    await waitFor(() => expect(screen.getAllByText(/^Tax snapshot mismatch$|^Credit exceeds original$/)).toHaveLength(3));
    window.history.pushState({}, "", "/");
  });

  it("distinguishes not applicable from no data yet", async () => {
    svc.listLegalEntities.mockImplementation(() => page([{ id: 10, legal_name: "Acme Ltd", tax_regime: "LEGACY_MANUAL" }]));
    svc.getShadowSummary.mockResolvedValue({ compared: 0 });
    svc.listRemediationBatches.mockImplementation(() => page([]));
    renderAt("reports");
    expect(await screen.findAllByText("Applies once your entity uses governed tax.")).toHaveLength(2);   // anomalies, retro
    expect(await screen.findByText(/No shadow comparison yet/)).toBeInTheDocument();                     // legacy: no data yet
    expect(await screen.findByText("No remediation batches yet.")).toBeInTheDocument();
    cleanup();
    svc.listLegalEntities.mockImplementation(() => page([{ id: 11, legal_name: "Acme Governed", tax_regime: "GOVERNED" }]));
    svc.listRetroAnalyses.mockResolvedValue({ items: [] });
    renderAt("reports");
    expect(await screen.findByText("No retroactive analysis has affected your organization yet.")).toBeInTheDocument();
    expect(screen.getAllByText(/Applies to invoices issued under legacy manual tax/).length).toBeGreaterThan(0);
  });

  it("a refused or failing card stays on its card", async () => {
    svc.listRemediationBatches.mockRejectedValue(Object.assign(new Error("Forbidden"), { status: 403 }));
    svc.getShadowSummary.mockRejectedValue(new Error("Shadow summary unavailable"));
    renderAt("reports");
    expect(await screen.findByText("Your role can't open this report.")).toBeInTheDocument();
    expect(await screen.findByText("Shadow summary unavailable")).toBeInTheDocument();
    expect(await screen.findByText(/3 open finding\(s\)/)).toBeInTheDocument();                         // others still render
  });
});

