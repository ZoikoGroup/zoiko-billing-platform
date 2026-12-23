import { api } from "./api";

/**
 * Super Admin Command Center — Attention Engine, global search, and the
 * Metric Dictionary (ZB-SA-CMD-003 §10/§13/§10.1). Kept separate from
 * privilegedAccessService.js (Domain B/C) since these are cross-cutting
 * governance/shell concerns, not tenant-scoped data.
 */

export const listAttentionItems = (limit = 50) =>
  api.get("/api/super-admin/attention", { params: { limit } });

// Optional `since` (ISO time) adds new_since: open items that appeared after
// it. The Super Admin bell no longer uses this; it reads the unread count
// from superAdminNotificationsService.
export const getAttentionCounts = (since) =>
  api.get("/api/super-admin/attention/counts", since ? { params: { since } } : undefined);

export const acknowledgeAttentionItem = (itemId) =>
  api.post(`/api/super-admin/attention/${itemId}/acknowledge`, {});

export const assignAttentionItem = (itemId, ownerUserId) =>
  api.post(`/api/super-admin/attention/${itemId}/assign`, { owner_user_id: ownerUserId });

export const transitionAttentionItem = (itemId, toStatus, resolutionCode) =>
  api.post(`/api/super-admin/attention/${itemId}/transition`, {
    to_status: toStatus,
    resolution_code: resolutionCode || undefined,
  });

export const suppressAttentionItem = (itemId, reason, minutes) =>
  api.post(`/api/super-admin/attention/${itemId}/suppress`, { reason, minutes });

export const escalateAttentionItem = (itemId, reason) =>
  api.post(`/api/super-admin/attention/${itemId}/escalate`, { reason });

export const globalSearch = (q) =>
  api.get("/api/super-admin/search", { params: { q } });

export const getMetricDictionary = (domain) =>
  api.get("/api/super-admin/metric-dictionary", { params: domain ? { domain } : {} });

// ZB-SA-CMD-003 §18 — Domain B circuit breaker (session 6). Real,
// server-enforced (InvoiceService.finalize_invoice() itself checks this
// state) — not a UI-only switch. Every toggle carries a reason and is audited.
export const getInvoiceFinalizationBreaker = () =>
  api.get("/api/super-admin/circuit-breakers/tenant-invoice-finalization");

// `incident_reference` is NOT optional in practice: CircuitBreakerToggleRequest
// rejects any engage (enabled=false) without it. Sending it only when present
// keeps resume calls valid while making the engage case send what the server
// demands, rather than collecting it and dropping it on the floor.
export const setInvoiceFinalizationBreaker = (enabled, reason, incidentReference) =>
  api.put("/api/super-admin/circuit-breakers/tenant-invoice-finalization", {
    enabled,
    reason,
    incident_reference: incidentReference || undefined,
  });

// ZB-SA-CMD-003 §9 — generalized breaker catalog + break-glass toggle
// (session 7). Engaging REQUIRES an incident_reference; every engaged pause
// carries a mandatory bounded auto-expiry window.
export const getCircuitBreakerCatalog = () =>
  api.get("/api/super-admin/circuit-breakers");

export const getCircuitBreaker = (scope) =>
  api.get(`/api/super-admin/circuit-breakers/${scope}`);

export const setCircuitBreaker = (scope, { enabled, reason, incidentReference, autoExpireMinutes }) =>
  api.put(`/api/super-admin/circuit-breakers/${scope}`, {
    enabled,
    reason,
    incident_reference: incidentReference || undefined,
    auto_expire_minutes: autoExpireMinutes ?? undefined,
  });

// §9 maker-checker path: stage a breaker change for a second Super Admin.
export const proposeCircuitBreakerChange = (scope, { enabled, reason, incidentReference, autoExpireMinutes }) =>
  api.post(`/api/super-admin/circuit-breakers/${scope}/approval-request`, {
    enabled,
    reason,
    incident_reference: incidentReference || undefined,
    auto_expire_minutes: autoExpireMinutes ?? undefined,
  });

// §11 — Triage lens: one pane composing incidents, pipeline stages, safety
// controls and critical events from their real upstream sources.
// Concurrent callers (shell context, Hub, Platform dashboard) share one request;
// a result is also reused for 2 s so a poll cycle never fetches it twice.
let triageInflight = null;
let triageCache = { at: 0, value: null };
export const getTriageSummary = () => {
  if (triageInflight) return triageInflight;
  if (triageCache.value && Date.now() - triageCache.at < 2000) {
    return Promise.resolve(triageCache.value);
  }
  const p = api
    .get("/api/super-admin/triage/summary")
    .then((res) => {
      triageCache = { at: Date.now(), value: res };
      return res;
    })
    .finally(() => {
      if (triageInflight === p) triageInflight = null;
    });
  triageInflight = p;
  return p;
};

export const getFinancialConsistency = () =>
  api.get("/api/super-admin/financial-consistency");

export const getFinancialOperationsSummary = () =>
  api.get("/api/super-admin/financial-operations");

// ZB-SA-CMD-003 — Billing Command Center (Domain B read models) backing the
// /super-admin/billing-command-center page.
export const getBillingCommandOverview = () =>
  api.get("/api/super-admin/billing-command-center/overview");

export const getBillingCommandTrend = (granularity, currency) =>
  api.get("/api/super-admin/billing-command-center/trend", {
    params: { granularity, currency: currency || undefined },
  });

export const listBillingOverdueInvoices = (limit = 10) =>
  api.get("/api/super-admin/billing-command-center/overdue-invoices", {
    params: { limit },
  });

export const listBillingCollectionsRisk = (limit = 10) =>
  api.get("/api/super-admin/billing-command-center/collections-risk", {
    params: { limit },
  });

export const listBillingRecentActivity = (limit = 8) =>
  api.get("/api/super-admin/billing-command-center/recent-activity", {
    params: { limit },
  });

// Phase 4 (G-05) — real server-side latency + error-rate telemetry for
// /api/super-admin/* (sliding window; single-process, resets on restart).
export const getApiTelemetry = () =>
  api.get("/api/super-admin/telemetry/api");

// Phase 4 (G-03) — configuration governance inventory: DB-backed platform
// settings, code-declared operational thresholds, and environment capability
// status (presence only). Requires the platform_config.read capability.
export const getConfigurationInventory = () =>
  api.get("/api/super-admin/configuration");

export const getLaunchReadiness = () =>
  api.get("/api/super-admin/launch-readiness");

// ── Financial Operations detail pages — Invoice Engine, Payments &
// Disputes, Balances & Allocations, Credits/Adjustments/Refunds, Tax.
// Cross-tenant read models backing the 7 Financial Operations sub-pages.

export const getInvoiceStatusDistribution = () =>
  api.get("/api/super-admin/financial-operations/invoice-status-distribution");

export const getInvoiceDeliveryDiagnostics = () =>
  api.get("/api/super-admin/financial-operations/invoice-delivery-diagnostics");

export const listFailedPayments = (limit = 50) =>
  api.get("/api/super-admin/financial-operations/failed-payments", { params: { limit } });

export const listDunningCases = (limit = 50) =>
  api.get("/api/super-admin/financial-operations/dunning-cases", { params: { limit } });

export const listAllocationExceptions = (limit = 50) =>
  api.get("/api/super-admin/financial-operations/allocation-exceptions", { params: { limit } });

export const listCreditApplications = (limit = 50) =>
  api.get("/api/super-admin/financial-operations/credit-applications", { params: { limit } });

export const listCreditNotesAdmin = (limit = 50) =>
  api.get("/api/super-admin/financial-operations/credit-notes", { params: { limit } });

export const listRefundsAdmin = (limit = 50) =>
  api.get("/api/super-admin/financial-operations/refunds", { params: { limit } });

export const listWriteOffsAdmin = (limit = 50) =>
  api.get("/api/super-admin/financial-operations/write-offs", { params: { limit } });

export const getTaxSummary = (dateFrom, dateTo) =>
  api.get("/api/super-admin/financial-operations/tax-summary", {
    params: { date_from: dateFrom || undefined, date_to: dateTo || undefined },
  });

// ── Reconciliation (REC-01 / ISS-017) ────────────────────────────────────

// `compareProcessor`/`rangeStart`/`rangeEnd`/`organizationId` are all
// optional — omitting them preserves the original internal-checks-only,
// platform-wide run exactly, matching the backend's
// TriggerReconciliationRunRequest defaults.
export const triggerReconciliationRun = ({ compareProcessor = false, rangeStart, rangeEnd, organizationId } = {}) =>
  api.post("/api/super-admin/reconciliation-runs/run", {
    compare_processor: compareProcessor,
    range_start: compareProcessor ? rangeStart : undefined,
    range_end: compareProcessor ? rangeEnd : undefined,
    organization_id: organizationId ? Number(organizationId) : undefined,
  });

export const listReconciliationRuns = (limit = 10) =>
  api.get("/api/super-admin/reconciliation-runs", { params: { limit } });

export const getReconciliationRun = (runId) =>
  api.get(`/api/super-admin/reconciliation-runs/${runId}`);

export const acknowledgeReconciliationException = (exceptionId, note) =>
  api.post(`/api/super-admin/reconciliation-exceptions/${exceptionId}/acknowledge`, {
    note: note || undefined,
  });

export const resolveReconciliationException = (exceptionId, note) =>
  api.post(`/api/super-admin/reconciliation-exceptions/${exceptionId}/resolve`, { note });

// ── Plane 1 Commercial Billing ─────────────────────────────────────────

// Quotes
export const createCommercialQuote = (data) =>
  api.post("/api/super-admin/commercial-billing/quotes", data);

export const listCommercialQuotes = (params = {}) =>
  api.get("/api/super-admin/commercial-billing/quotes", { params });

export const getCommercialQuote = (quoteId) =>
  api.get(`/api/super-admin/commercial-billing/quotes/${quoteId}`);

export const sendCommercialQuote = (quoteId) =>
  api.post(`/api/super-admin/commercial-billing/quotes/${quoteId}/send`, {});

export const approveCommercialQuote = (quoteId) =>
  api.post(`/api/super-admin/commercial-billing/quotes/${quoteId}/approve`, {});

export const rejectCommercialQuote = (quoteId, reason) =>
  api.post(`/api/super-admin/commercial-billing/quotes/${quoteId}/reject`, { reason });

export const convertCommercialQuote = (quoteId, dueDate) =>
  api.post(`/api/super-admin/commercial-billing/quotes/${quoteId}/convert`, null, {
    params: dueDate ? { due_date: dueDate } : {},
  });

export const addCommercialQuoteItem = (quoteId, data) =>
  api.post(`/api/super-admin/commercial-billing/quotes/${quoteId}/items`, data);

export const setCommercialQuoteDiscount = (quoteId, data) =>
  api.post(`/api/super-admin/commercial-billing/quotes/${quoteId}/discount`, data);

// Platform Invoices
export const createPlatformInvoice = (data) =>
  api.post("/api/super-admin/commercial-billing/invoices", data);

export const listPlatformInvoices = (params = {}) =>
  api.get("/api/super-admin/commercial-billing/invoices", { params });

export const getPlatformInvoice = (invoiceId) =>
  api.get(`/api/super-admin/commercial-billing/invoices/${invoiceId}`);

export const finalizePlatformInvoice = (invoiceId) =>
  api.post(`/api/super-admin/commercial-billing/invoices/${invoiceId}/finalize`, {});

export const voidPlatformInvoice = (invoiceId, reason) =>
  api.post(`/api/super-admin/commercial-billing/invoices/${invoiceId}/void`, { reason });

export const sendPlatformInvoice = (invoiceId) =>
  api.post(`/api/super-admin/commercial-billing/invoices/${invoiceId}/send`, {});

export const addPlatformInvoiceItem = (invoiceId, data) =>
  api.post(`/api/super-admin/commercial-billing/invoices/${invoiceId}/items`, data);

// Platform Payments
export const recordPlatformPayment = (data) =>
  api.post("/api/super-admin/commercial-billing/payments", data);

export const listPlatformPayments = (params = {}) =>
  api.get("/api/super-admin/commercial-billing/payments", { params });

export const allocatePlatformPayment = (paymentId, invoiceId, amount) =>
  api.post(`/api/super-admin/commercial-billing/payments/${paymentId}/allocate`, {
    invoice_id: invoiceId,
    amount,
  });

export const deallocatePlatformPayment = (paymentId, invoiceId) =>
  api.post(`/api/super-admin/commercial-billing/payments/${paymentId}/deallocate`, null, {
    params: { invoice_id: invoiceId },
  });

// Platform Reconciliation
export const triggerPlatformReconciliation = () =>
  api.post("/api/super-admin/commercial-billing/reconciliation/run", {});

export const listPlatformReconciliationRuns = (limit = 20) =>
  api.get("/api/super-admin/commercial-billing/reconciliation/runs", { params: { limit } });

// Evaluation Programs (§B3)
export const listEvaluationPrograms = () =>
  api.get("/api/super-admin/commercial-billing/evaluation-programs");

export const createEvaluationProgram = (data) =>
  api.post("/api/super-admin/commercial-billing/evaluation-programs", data);

export const setEvaluationProgramStatus = (programId, isActive) =>
  api.patch(`/api/super-admin/commercial-billing/evaluation-programs/${programId}/status`, { is_active: isActive });

// §B3 approval: records the calling Super Admin as approved_by (required
// before a program can be activated). Approval never activates by itself.
export const approveEvaluationProgram = (programId) =>
  api.post(`/api/super-admin/commercial-billing/evaluation-programs/${programId}/approve`);

// ── B3 — Email delivery health (read model over CommunicationAuditLog) ────
// Backs the CommandCenterHub's "Email Delivery" tile and its dedicated page.

export const getEmailDeliveryOverview = () =>
  api.get("/api/super-admin/email-delivery/overview");

export const listEmailDeliveryFailures = (skip = 0, limit = 50) =>
  api.get("/api/super-admin/email-delivery/failures", { params: { skip, limit } });

export const resendEmailDeliveryFailure = (logId) =>
  api.post(`/api/super-admin/email-delivery/failures/${logId}/resend`, {});

// B6 — synchronous SMTP test send against the effective platform SMTP config.
// Returns { success, message }; a failed send is success:false, not an HTTP error.
export const sendSmtpTestEmail = (recipientEmail) =>
  api.post("/api/super-admin/settings/email/test", { recipient_email: recipientEmail });

// Recent send decisions of the ZB-* mail pipeline (sent, failed, blocked, template off, de-duplicated). Read-only.
// params: { skip, limit, template_id, status, group: "reset_invites" }
export const listEmailDeliveryRecent = (params = {}) =>
  api.get("/api/super-admin/email-delivery/recent", { params });
