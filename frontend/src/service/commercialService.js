import { api } from "./api";

/**
 * Centralized Super Admin commercial-plane API client.
 *
 * Every Super Admin control-center page talks to the backend through this
 * module — components never call `fetch` directly. All endpoints are
 * Super-Admin-only on the backend (`get_current_super_admin`), so the
 * frontend routing guard is supplemental, never authoritative.
 *
 * No pricing values are invented anywhere in the UI: plans whose pricing
 * fields are NULL render as "—".
 */

// ── Platform dashboard stats ───────────────────────────────────────────
export const getPlatformDashboardStats = () =>
  api.get("/api/super-admin/dashboard/stats");

// ── Commercial accounts ────────────────────────────────────────────────
export const listCommercialAccounts = (params = {}) =>
  api.get("/api/super-admin/commercial-accounts", { params });

export const getCommercialAccount = (organizationId) =>
  api.get(`/api/super-admin/commercial-accounts/${organizationId}`);

// ── Consolidated commercial organization view (PHASE 9) ────────────────
export const getCommercialOrganizationDetail = (organizationId) =>
  api.get(`/api/super-admin/commercial-organizations/${organizationId}`);

// ── Organization identity profile (super-admin scope) ──────────────────
export const getOrganizationProfile = (organizationId) =>
  api.get(`/api/organizations/${organizationId}`);

// ── Organization lifecycle (super-admin scope) ──────────────────────────
export const createOrganization = (data) =>
  api.post("/api/organizations/", data);

// PERMANENT tenant hard-delete. The backend re-checks that `confirmation`
// equals the organization code and stores `reason` on the platform audit
// trail. Large tenants take a while to unwind, hence the longer timeout.
// An organization with invoices or payments is refused unless
// `deleteFinancialRecords` confirms a data-erasure request.
export const purgeOrganization = (organizationId, { reason, confirmation, deleteFinancialRecords = false }) =>
  api.post(
    `/api/super-admin/organizations/${organizationId}/purge`,
    { reason, confirmation, delete_financial_records: deleteFinancialRecords },
    { timeout: 120000 }
  );

// Read-only: user/invoice/payment counts a purge would destroy, and whether
// this actor may delete the organization at all.
export const getOrganizationPurgePreview = (organizationId) =>
  api.get(`/api/super-admin/organizations/${organizationId}/purge-preview`);

// The backend's authoritative country → default-currency map (the same one
// registration uses), so New Organization can offer only countries and
// currencies the backend will accept.
export const getCountryDefaults = () =>
  api.get("/api/auth/country-defaults");

export const setOrganizationStatus = (organizationId, isActive) =>
  api.patch(`/api/organizations/${organizationId}/status`, undefined, {
    params: { is_active: isActive },
  });

// ── Billing classification (ZB-COM-BILL-001 Phase 2) ────────────────────
export const updateBillingClassification = (organizationId, billingClassification, reason) =>
  api.patch(`/api/organizations/${organizationId}/billing-classification`, {
    billing_classification: billingClassification,
    reason,
  });

// ── Commercial plans ───────────────────────────────────────────────────
export const listCommercialPlans = (params = {}) =>
  api.get("/api/super-admin/commercial-plans", { params });

export const getCommercialPlan = (planId) =>
  api.get(`/api/super-admin/commercial-plans/${planId}`);

export const createCommercialPlan = (data) =>
  api.post("/api/super-admin/commercial-plans", data);

export const updateCommercialPlan = (planId, data) =>
  api.patch(`/api/super-admin/commercial-plans/${planId}`, data);

export const setCommercialPlanStatus = (planId, status) =>
  api.patch(`/api/super-admin/commercial-plans/${planId}/status`, { status });

export const setCommercialPlanDefault = (planId, isDefault) =>
  api.put(`/api/super-admin/commercial-plans/${planId}/default`, { is_default: isDefault });

// ── Commercial subscriptions ───────────────────────────────────────────
export const listCommercialSubscriptions = (params = {}) =>
  api.get("/api/super-admin/commercial-subscriptions", { params });

export const getCommercialSubscription = (organizationId) =>
  api.get(`/api/super-admin/commercial-subscriptions/${organizationId}`);

export const createCommercialSubscription = (data) =>
  api.post("/api/super-admin/commercial-subscriptions", data);

export const setCommercialSubscriptionStatus = (subscriptionId, status, extra = {}) =>
  api.patch(`/api/super-admin/commercial-subscriptions/${subscriptionId}/status`, { status, ...extra });

// Item 378: {allowed, message, amount, currency, interval} of the first platform invoice. Read only.
export const getFirstPlatformInvoice = ({ organizationId, planId, subscriptionId }) =>
  api.get("/api/super-admin/commercial-subscriptions/first-invoice", {
    params: { organization_id: organizationId, plan_id: planId, ...(subscriptionId ? { subscription_id: subscriptionId } : {}) },
  });

// Repair an ACTIVE subscription that has no period dates: mode "invoice"
// (current period starts now, one invoice) or "complimentary" (reason required).
export const backfillCommercialSubscriptionBilling = (subscriptionId, data) =>
  api.post(`/api/super-admin/commercial-subscriptions/${subscriptionId}/backfill-billing`, data);

// Phase 3F F5 — plan change supersedes the open subscription with one on the
// target plan (history preserved, both audit trails written server-side).
export const changeCommercialSubscriptionPlan = (subscriptionId, data) =>
  api.post(`/api/super-admin/commercial-subscriptions/${subscriptionId}/change-plan`, data);

// Phase 3F F10 — honest Plane 1 reporting read model (counts + MRR honesty).
export const getSaasCommercialReporting = () =>
  api.get("/api/super-admin/commercial-reporting");

// ── Platform audit logs (PHASE 11) ──────────────────────────────────────
export const listPlatformAuditLogs = (params = {}) =>
  api.get("/api/super-admin/audit-logs", { params });

export const verifyAuditChain = () =>
  api.get("/api/super-admin/audit-logs/verify");

// ── Subscription lifecycle audit feed (PHASE 13) ────────────────────────
// Read-only projection over billing_audit_logs (entity_type=CommercialSubscription),
// surfaced separately from the platform-plane feed above since it's a
// different underlying audit table — see backend router docstring.
export const listSubscriptionAuditLogs = (params = {}) =>
  api.get("/api/super-admin/subscription-audit-logs", { params });

// ── Super Admin platform users (actor filter options) ───────────────────
export const listSuperAdminUsers = (params = {}) =>
  api.get("/api/super-admin/users", { params });

// ── Versioned price catalog (ZB-COM-BILL-001 §T1, Phase 4) ──────────────
export const listCommercialPlanVersions = (planId) =>
  api.get(`/api/super-admin/commercial-plans/${planId}/versions`);

// ── Entitlement catalog (ZB-COM-ENT-001 Part 1 §12–§13, read-only) ─────────
export const listEntitlementDefinitions = (params = {}) =>
  api.get("/api/super-admin/commercial-entitlement-definitions", { params });

export const getEntitlementDefinition = (definitionId) =>
  api.get(`/api/super-admin/commercial-entitlement-definitions/${definitionId}`);

export const listPlanVersionEntitlements = (versionId) =>
  api.get(`/api/super-admin/commercial-plan-versions/${versionId}/entitlements`);

export const getCommercialPlanVersion = (versionId) =>
  api.get(`/api/super-admin/commercial-plan-versions/${versionId}`);

export const createCommercialPlanVersion = (planId, data) =>
  api.post(`/api/super-admin/commercial-plans/${planId}/versions`, data);

export const submitCommercialPlanVersion = (versionId, reason) =>
  api.post(`/api/super-admin/commercial-plan-versions/${versionId}/submit`, { reason });

export const approveCommercialPlanVersion = (versionId) =>
  api.post(`/api/super-admin/commercial-plan-versions/${versionId}/approve`, {});

export const rejectCommercialPlanVersion = (versionId, rejectionReason) =>
  api.post(`/api/super-admin/commercial-plan-versions/${versionId}/reject`, {
    rejection_reason: rejectionReason,
  });

export const archiveCommercialPlanVersion = (versionId) =>
  api.post(`/api/super-admin/commercial-plan-versions/${versionId}/archive`, {});

// Item 350: one organization's contract features, and asking to set one to No
// (a different Super Admin approves it, like every other override).
export const getContractFeatures = (organizationId) =>
  api.get(`/api/super-admin/organizations/${organizationId}/contract-features`);

export const setContractFeatureNo = (organizationId, definitionId, reason) =>
  api.post(`/api/super-admin/organizations/${organizationId}/contract-features/${definitionId}/set-no`, { reason });

// ── Commercial overrides (ZB-COM-ENT-001 Part 2 §16.1, dual-approval) ───
// Draft -> submit -> approve/reject lifecycle, mirroring the catalog-version
// endpoints above. At most one live APPROVED override may exist per
// (organization, entitlement key) — the backend enforces this and returns a
// 400 if violated; the frontend surfaces that error, it never pre-blocks it.
export const listCommercialOverrides = (params = {}) =>
  api.get("/api/super-admin/commercial-overrides", { params });

export const getCommercialOverride = (overrideId) =>
  api.get(`/api/super-admin/commercial-overrides/${overrideId}`);

export const createCommercialOverride = (data) =>
  api.post("/api/super-admin/commercial-overrides", data);

export const submitCommercialOverride = (overrideId, reason) =>
  api.post(`/api/super-admin/commercial-overrides/${overrideId}/submit`, { reason });

export const approveCommercialOverride = (overrideId) =>
  api.post(`/api/super-admin/commercial-overrides/${overrideId}/approve`, {});

export const rejectCommercialOverride = (overrideId, rejectionReason) =>
  api.post(`/api/super-admin/commercial-overrides/${overrideId}/reject`, {
    rejection_reason: rejectionReason,
  });

export const revokeCommercialOverride = (overrideId, reason) =>
  api.post(`/api/super-admin/commercial-overrides/${overrideId}/revoke`, { reason });

// The submitter pulls back their own pending override (they cannot reject it).
export const withdrawCommercialOverride = (overrideId, reason) =>
  api.post(`/api/super-admin/commercial-overrides/${overrideId}/withdraw`, { reason });

// ── Billing kill switch (ZB-COM-BILL-001 §30.1) ─────────────────────────
export const getBillingKillSwitch = () =>
  api.get("/api/super-admin/billing-kill-switch");

export const setBillingKillSwitch = (enabled, reason) =>
  api.put("/api/super-admin/billing-kill-switch", { enabled, reason });

// ── Production Acceptance Center (ZB-COM-BILL-001 §26) ──────────────────
export const getProductionAcceptanceReport = () =>
  api.get("/api/super-admin/production-acceptance");

// ── Phase 3A organizations workspace ────────────────────────────────────
// Directory + overview read models: identity, lifecycle and operational
// counts only — the backend never returns monetary values here, so there
// is nothing to aggregate or derive client-side.
export const listOrganizations = (params = {}) =>
  api.get("/api/super-admin/organizations", { params });

// Item 335: copy the setup of one group company to another. The preview has counts only; `mark` names the preview that was looked at.
export const previewSetupCopy = (sourceId, targetId) => api.post("/api/super-admin/setup-copy/preview", { source_id: sourceId, target_id: targetId });
export const copySetup = (body) => api.post("/api/super-admin/setup-copy", body);

export const getOrganizationOverview = (organizationId) =>
  api.get(`/api/super-admin/organizations/${organizationId}/overview`);

// ── Phase 3C governed lifecycle transitions ─────────────────────────────
// The backend validates the transition against its state machine, records
// the mandatory reason, actor and a correlation id in the platform audit
// trail, and keeps Organization.is_active in lockstep.
export const transitionOrganizationLifecycle = (organizationId, target, reason) =>
  api.post(`/api/super-admin/organizations/${organizationId}/lifecycle-transition`, {
    target,
    reason,
  });

// ── Phase 3C platform lifecycle & onboarding (fleet-wide read model) ────
// Per-state organization counts, the onboarding pipeline with evidence-based
// readiness, blocked tenants with their last recorded transition, and recent
// lifecycle audit events — all composed server-side.
export const getPlatformLifecycle = () =>
  api.get("/api/super-admin/platform/lifecycle");

// ── ZB-COM-ENT-001 Part 3 §16 — draft-version editing ────────────────────
// Rejected server-side unless the version is still DRAFT — publishing
// always means a NEW plan_version_id, never an edit of a published row.
export const updateCommercialPlanVersion = (versionId, data) =>
  api.patch(`/api/super-admin/commercial-plan-versions/${versionId}`, data);

export const setCommercialPlanVersionEntitlement = (versionId, definitionId, value, isContracted = false) =>
  api.put(`/api/super-admin/commercial-plan-versions/${versionId}/entitlements/${definitionId}`, {
    value, is_contracted: isContracted,
  });

// ── Usage diagnostics (ZB-COM-ENT-001 Part 3 §16) ────────────────────────
export const listCommercialUsageCounters = (params = {}) =>
  api.get("/api/super-admin/commercial-usage-counters", { params });

// ── Plan-change queue (ZB-COM-ENT-001 Part 3 §16) ────────────────────────
export const listCommercialSubscriptionChanges = (params = {}) =>
  api.get("/api/super-admin/commercial-subscription-changes", { params });

export const getCommercialSubscriptionChange = (changeId) =>
  api.get(`/api/super-admin/commercial-subscription-changes/${changeId}`);

export const reverseCommercialSubscriptionChange = (changeId, reason) =>
  api.post(`/api/super-admin/commercial-subscription-changes/${changeId}/reverse`, { reason });

// ── Trial controls (ZB-COM-ENT-001 Part 3 §16) ───────────────────────────
export const getCommercialAccountTrialStatus = (organizationId) =>
  api.get(`/api/super-admin/commercial-accounts/${organizationId}/trial-status`);

// ── Commercial analytics (ZB-COM-ENT-001 Part 3 §18, backend-only surface —
//    used ad hoc from Super Admin tooling, not a dedicated dashboard page) ──
export const getCommercialEntitlementDrift = (deep = false) =>
  api.get("/api/super-admin/commercial-analytics/entitlement-drift", { params: deep ? { deep: true } : {} });

export const getCommercialFailedPlanTransitions = () =>
  api.get("/api/super-admin/commercial-analytics/failed-plan-transitions");

// ── Webhook inbox (P0-6; counts and metadata only) ─────────────────────
export const getWebhookInboxSummary = () => api.get("/api/super-admin/webhook-inbox/summary");
export const getWebhookInboxEvents = (status) =>
  api.get("/api/super-admin/webhook-inbox/events", { params: status ? { status } : {} });
export const replayWebhookInboxEvent = (id, stepUp = {}) =>
  api.post(`/api/super-admin/webhook-inbox/events/${id}/replay`, stepUp);

// ── Plan Management (Super Admin) ────────────────────────────────────────
// Every organization next to its current Zoiko plan, and a single audited
// action to set any organization's plan (reason mandatory).
export const listPlanManagementOrganizations = (params = {}) =>
  api.get("/api/super-admin/plan-management/organizations", { params });

export const assignOrganizationPlan = (organizationId, { planId, reason, activation = "pending" }) =>
  api.post(`/api/super-admin/plan-management/organizations/${organizationId}/plan`, {
    plan_id: planId,
    reason,
    activation,
  });

// ── Operations health (Task 12; aggregate per-scope metrics, no customer data) ──
export const getOpsHealth = () => api.get("/api/v1/super-admin/ops-health");
// T4 (22 Dec 2026): the 14-day baseline, the thresholds it proposes, and accepting some of them (MFA, reason, audited)
export const getOpsBaseline = (factor = 1.5) => api.get("/api/v1/super-admin/ops-health/baseline", { params: { factor } });
export const acceptOpsThresholds = (body) => api.post("/api/v1/super-admin/ops-health/baseline/accept", body);

// ── Role alignment (15 Dec 2026): what each new role rule would refuse or hold; counts only ──
export const getRoleAlignmentReport = (days = 30) => api.get("/api/super-admin/role-alignment/would-refuse", { params: { days } });

// ── Rollout controls (17 Dec 2026): flag modes in the database, per tenant ──
const RO = "/api/super-admin/rollout";
export const getRolloutConsole = (days = 30) => api.get(RO, { params: { days } });
export const setRolloutFlag = (key, body) => api.put(`${RO}/flags/${encodeURIComponent(key)}`, body);
export const rolloutBackToAudit = (key, body) => api.post(`${RO}/flags/${encodeURIComponent(key)}/back-to-audit`, body);
export const confirmRolloutChange = (id, body) => api.post(`${RO}/changes/${id}/confirm`, body);
export const rejectRolloutChange = (id, body) => api.post(`${RO}/changes/${id}/reject`, body);
export const declineRolloutAsk = (id, reason) => api.post(`${RO}/asks/${id}/decline`, { reason });
export const withdrawRolloutChange = (id) => api.post(`${RO}/changes/${id}/withdraw`, {});
