import { api } from "../../service/api";
import { invalidateGlobalBillingConfig } from "../../service/billingConfigCache";
import { ENDPOINTS } from "../../service/billingEndpoints";
import { invalidateOrganizationDetailsCache } from "../../service/orgAdminService";

/**
 * Tenant Settings → Taxes (ZB-TAX-ARCH-001 Phase 5b): the tenant tax APIs
 * under /api/v1/tax. Every route is scoped to the caller's organization by
 * the backend; platform staff are refused. Proposals need org_admin /
 * billing_admin, decisions a different finance_approver: the backend
 * enforces both, the screens only reflect them.
 */

const T = "/api/v1/tax";

/** Phase 5c (gate 06). kind: registration | legal_basis | activation | classification | regime_change. */
export const getTenantEvidenceBundle = (kind, id, format = "json") =>
  api.get(`${T}/evidence-bundles/${kind}/${id}`, { params: { format } });
const page = (params = {}) => ({ params: { limit: 50, ...params } });

// ── Reference and names ────────────────────────────────────────────────
export const listJurisdictions = ({ cursor } = {}) => api.get(`${T}/jurisdictions`, page({ cursor, limit: 200 }));
export const listTaxTypes = ({ cursor } = {}) => api.get(`${T}/tax-types`, page({ cursor, limit: 200 }));
export const listPeople = ({ cursor } = {}) => api.get(`${T}/people`, page({ cursor, limit: 200 }));
export const listCoverage = ({ cursor } = {}) => api.get(`${T}/coverage`, page({ cursor, limit: 200 }));
export const listTaxCodes = () => api.get(`${T}/tax-codes`);

// ── T1/T2 legal entities and T5 regime ─────────────────────────────────
export const listLegalEntities = ({ cursor } = {}) => api.get(`${T}/legal-entities`, page({ cursor }));
export const createLegalEntity = (body) => api.post(`${T}/legal-entities`, body);
// Item 382: the default company's details are saved in My Organization and Billing Settings too.
const everywhere = (saved) => {
  invalidateOrganizationDetailsCache();
  invalidateGlobalBillingConfig();
  return saved;
};
export const updateLegalEntity = (id, body) => api.patch(`${T}/legal-entities/${id}`, body).then(everywhere);
/** Item 327: the name offered on the company, as HMRC or ABN Lookup shows it. */
export const applyCheckedName = (id, name) => api.post(`${T}/legal-entities/${id}/use-checked-name`, { name }).then(everywhere);
/** Item 342: the normal edit of the company, with a reason. */
export const applyCheckedAddress = (id, body) => api.post(`${T}/legal-entities/${id}/use-checked-address`, body).then(everywhere);
export const setDefaultLegalEntity = (id) => api.post(`${T}/legal-entities/${id}/set-default`);
export const getRegimeEligibility = (id) => api.get(`${T}/legal-entities/${id}/regime-eligibility`);
export const proposeRegimeChange = (id, body) => api.post(`${T}/legal-entities/${id}/regime`, body);
export const listRegimeChanges = ({ seller_entity_id, cursor } = {}) =>
  api.get(`${T}/regime-changes`, page({ seller_entity_id, cursor }));
export const withdrawRegimeChange = (id) => api.post(`${T}/regime-changes/${id}/withdraw`);

// ── T3 registrations and legal bases ───────────────────────────────────
export const listRegistrations = ({ seller_entity_id, cursor } = {}) =>
  api.get(`${T}/registrations`, page({ seller_entity_id, cursor }));
export const createRegistration = (body) => api.post(`${T}/registrations`, body);
export const listLegalBases = ({ cursor } = {}) => api.get(`${T}/legal-bases`, page({ cursor }));
export const proposeLegalBasis = (body) => api.post(`${T}/legal-bases`, body);
export const withdrawLegalBasis = (id) => api.post(`${T}/legal-bases/${id}/withdraw`);

/** kind: registrations | legal-bases | exemption-certificates | manual-resolutions */
export function uploadEvidence(kind, id, file, sha256) {
  const form = new FormData();
  form.append("file", file);
  if (sha256) form.append("sha256", sha256);
  return api.post(`${T}/${kind}/${id}/evidence`, form);
}

/** Item 325: the replaced file is kept; the reason goes to the audit log. */
export function replaceCertificate(id, file, reason) {
  const form = new FormData();
  form.append("file", file);
  form.append("reason", reason);
  return api.post(`${T}/registrations/${id}/certificate/replace`, form);
}
export const getCertificateFile = (id, version) => api.get(`${T}/registrations/${id}/certificates/${version}`, { responseType: "blob" });

// ── T4 activations ─────────────────────────────────────────────────────
export const listActivations = ({ seller_entity_id, cursor } = {}) =>
  api.get(`${T}/activations`, page({ seller_entity_id, cursor }));
export const proposeActivation = (body) => api.post(`${T}/activations`, body);
export const withdrawActivation = (id) => api.post(`${T}/activations/${id}/withdraw`);
export const getActivationEffective = (id, on) => api.get(`${T}/activations/${id}/effective`, { params: { date: on } });
export const listProviderConnections = ({ seller_entity_id, cursor } = {}) =>
  api.get(`${T}/provider-connections`, page({ seller_entity_id, cursor }));

// ── T6 product classification ──────────────────────────────────────────
export const listClassifications = ({ cursor, product_id } = {}) => api.get(`${T}/product-classifications`, page({ cursor, product_id }));
export const proposeClassification = (body) => api.post(`${T}/product-classifications`, body);
export const previewClassificationImpact = (productIds) =>
  api.post(`${T}/product-classifications/impact-preview`, { product_ids: productIds });
export const decideClassification = (id, approve, body = {}) =>
  api.post(`${T}/product-classifications/${id}/${approve ? "approve" : "reject"}`, body);
export const withdrawClassification = (id) => api.post(`${T}/product-classifications/${id}/withdraw`);
export const searchProducts = (search) => api.get(ENDPOINTS.PRODUCTS, { params: { search_term: search || undefined, per_page: 50 } });

// ── T7 customer tax evidence ───────────────────────────────────────────
export const searchCustomers = (search) => api.get(ENDPOINTS.CUSTOMERS, { params: { search_term: search || undefined, per_page: 50 } });
export const getCustomerTaxEvidence = (customerId) => api.get(`${T}/customers/${customerId}/tax-evidence`);
export const recordTaxAddress = (customerId, body) => api.post(`${T}/customers/${customerId}/tax-addresses`, body);
export const resolveTaxAddress = (customerId, addressId) =>
  api.post(`${T}/customers/${customerId}/tax-addresses/${addressId}/resolve`);
export const proposeManualResolution = (customerId, addressId, body) =>
  api.post(`${T}/customers/${customerId}/tax-addresses/${addressId}/manual-resolutions`, body);
export const listManualResolutions = ({ address_id, cursor } = {}) =>
  api.get(`${T}/manual-resolutions`, page({ address_id, cursor }));
export const decideManualResolution = (id, approve, body = {}) =>
  api.post(`${T}/manual-resolutions/${id}/${approve ? "approve" : "reject"}`, body);
export const withdrawManualResolution = (id) => api.post(`${T}/manual-resolutions/${id}/withdraw`);
export const addTaxId = (customerId, body) => api.post(`${T}/customers/${customerId}/tax-ids`, body);
export const recordTaxIdCheck = (id, body) => api.post(`${T}/tax-ids/${id}/verification`, body);
export const retireTaxId = (id) => api.post(`${T}/tax-ids/${id}/retire`);
export const addCertificate = (customerId, body) => api.post(`${T}/customers/${customerId}/exemption-certificates`, body);
export const revokeCertificate = (id) => api.post(`${T}/exemption-certificates/${id}/revoke`);

// ── T8 review items ────────────────────────────────────────────────────
export const listReviewItems = ({ include_resolved, kinds, cursor } = {}) =>
  api.get(`${T}/review-items`, page({ include_resolved, kind: kinds?.length ? kinds.join(",") : undefined, cursor }));
export const resolveReviewItem = (id) => api.post(`${T}/review-items/${id}/resolve`);

// ── Phase 5c: T10 reports (org admin, finance approver) ─────────────────
/** format: json | csv (an audited export). */
export const getOvercollectionReport = (format = "json") =>
  api.get(`${T}/reports/legacy-discount-overcollection`, { params: { format } });
export const getDuplicateRowsReport = (format = "json") =>
  api.get(`${T}/reports/duplicate-tax-rows`, { params: { format } });

// ── Phase 5c: provider connections (credentials are write-only) ─────────
export const listProviders = () => api.get(`${T}/providers`);
export const proposeProviderConnection = (body) => api.post(`${T}/provider-connections`, body);
/** action: approve | reject | withdraw | resume | resume-approve | resume-reject | test */
export const providerConnectionAction = (id, action, body) =>
  api.post(`${T}/provider-connections/${id}/${action}`, body);
export const decideProviderConnection = (id, approve, body = {}) =>
  providerConnectionAction(id, approve ? "approve" : "reject", body);
export const withdrawProviderConnection = (id) => providerConnectionAction(id, "withdraw");
export const setProviderCredentials = (id, secret) => api.put(`${T}/provider-connections/${id}/credentials`, { secret });
export const revokeProviderCredentials = (id, reason) =>
  api.post(`${T}/provider-connections/${id}/credentials/revoke`, { reason });

// ── Phase 5c: provider transactions (the stuck-transaction view) ────────
export const listProviderTransactions = ({ state, cursor } = {}) =>
  api.get(`${T}/provider-transactions`, page({ state: state || undefined, cursor }));
/** action: check-state | retry | void-request | void-approve (void-approve carries the MFA factor). */
export const providerTransactionAction = (id, action, body) =>
  api.post(`${T}/provider-transactions/${id}/${action}`, body);

// ── Phase 5c PR 3: T9 reference rates; connection mode change ───────────
export const lookupReferenceRates = ({ jurisdiction_id, as_of }) =>
  api.get(`${T}/rates`, { params: { jurisdiction_id, as_of: as_of || undefined } });
/** mode: ESTIMATE_ONLY (safe mode) | COMMIT; same connection and credentials. */
export const requestModeChange = (id, mode, reason) =>
  api.post(`${T}/provider-connections/${id}/mode-change`, { mode, reason });
/** Approve needs MFA step-up (code / recovery_code in body); reject needs a reason. */
export const decideModeChange = (id, approve, body = {}) =>
  api.post(`${T}/provider-connections/${id}/mode-change/${approve ? "approve" : "reject"}`, body);
export const withdrawModeChange = (id) => api.post(`${T}/provider-connections/${id}/mode-change/withdraw`);

// ── Phase 5d PR 2: tenant MFA (step-up only; login is unchanged) ────────
const AUTH = "/api/auth/mfa";
export const getMfaStatus = () => api.get(`${AUTH}/status`);
export const startMfa = () => api.post(`${AUTH}/setup/start`);
export const verifyMfa = (code) => api.post(`${AUTH}/setup/verify`, { code });
/** Phase 5d-F: needs the password AND a current code (6–8 digits) or a recovery code. */
export const disableMfa = (currentPassword, factor) => {
  const value = String(factor || "").trim().replace(/\s/g, "");
  return api.post(`${AUTH}/disable`, {
    current_password: currentPassword,
    ...(/^\d{6,8}$/.test(value) ? { code: value } : { recovery_code: value }),
  });
};
export const listMfaUsers = () => api.get(`${T}/mfa/users`);
export const requestMfaReset = (userId, reason) => api.post(`${T}/mfa/users/${userId}/reset-request`, { reason });
export const approveMfaReset = (userId) => api.post(`${T}/mfa/users/${userId}/reset-approve`);
export const cancelMfaReset = (userId) => api.post(`${T}/mfa/users/${userId}/reset-cancel`);

// ── Phase 7 PR 1: shadow compare (the entity stays legacy) ──────────────
export const listShadowEnrolments = ({ seller_entity_id, cursor } = {}) =>
  api.get(`${T}/shadow/enrolments`, page({ seller_entity_id, cursor }));
export const proposeShadow = (body) => api.post(`${T}/shadow/enrolments`, body);
export const decideShadow = (id, approve, body = {}) =>
  api.post(`${T}/shadow/enrolments/${id}/${approve ? "approve" : "reject"}`, body);
export const withdrawShadow = (id) => api.post(`${T}/shadow/enrolments/${id}/withdraw`);
export const endShadow = (id, reason) => api.post(`${T}/shadow/enrolments/${id}/end`, reason ? { reason } : {});
export const getShadowSummary = ({ seller_entity_id } = {}) =>
  api.get(`${T}/shadow/summary`, { params: { seller_entity_id: seller_entity_id || undefined } });
export const listShadowComparisons = ({ seller_entity_id, outcome, cause, cursor } = {}) =>
  api.get(`${T}/shadow/comparisons`, page({ seller_entity_id: seller_entity_id || undefined,
    outcome: outcome || undefined, cause: cause || undefined, cursor }));
export const exportShadowComparisons = ({ seller_entity_id, outcome, cause } = {}) =>
  api.get(`${T}/shadow/comparisons`, { params: { format: "csv", seller_entity_id: seller_entity_id || undefined,
    outcome: outcome || undefined, cause: cause || undefined } });
export const getShadowComparison = (id) => api.get(`${T}/shadow/comparisons/${id}`);

// ── Phase 8 PR 4: retroactive analysis (this organization only) ─
export const listRetroAnalyses = () => api.get(`${T}/retro-analyses`);
export const listRetroDocuments = (id, { cursor } = {}) => api.get(`${T}/retro-analyses/${id}/documents`, page({ cursor }));
export const exportRetroDocuments = (id) => api.get(`${T}/retro-analyses/${id}/documents`, { params: { format: "csv" } });

// ── Phase 7 PR 4: targeted remediation (preview by default; two people) ─
export const getOvercollectionRemediation = () => api.get(`${T}/remediation/overcollection/preview`);
export const getDuplicateRemediation = () => api.get(`${T}/remediation/duplicates/preview`);
export const listRemediationBatches = ({ cursor } = {}) => api.get(`${T}/remediation/batches`, page({ cursor }));
/** kind: OVERCOLLECTION_CREDIT | DUPLICATE_ROWS */
export const proposeRemediation = (kind, invoiceIds, reason) =>
  api.post(`${T}/remediation/batches`, { kind, invoice_ids: invoiceIds, reason });
export const decideRemediation = (id, approve, body = {}) =>
  api.post(`${T}/remediation/batches/${id}/${approve ? "approve" : "reject"}`, body);
export const withdrawRemediation = (id) => api.post(`${T}/remediation/batches/${id}/withdraw`);
export const reverseRemediation = (id, reason) => api.post(`${T}/remediation/batches/${id}/reverse`, { reason });

// ── Task 13: tenant tax reporting (org admin, finance approver) ─────────
/** format: json | csv (CSV is an audited export). All values come from the backend. */
export const getLiabilityReport = (dateFrom, dateTo, format = "json") =>
  api.get(`${T}/reports/liabilities`, { params: { date_from: dateFrom, date_to: dateTo, format } });
export const getRuleHistoryReport = (dateFrom, dateTo) =>
  api.get(`${T}/reports/rule-history`, { params: { date_from: dateFrom, date_to: dateTo } });
export const getFailedCalculationsReport = () => api.get(`${T}/reports/failed-calculations`);
/** Draft invoices of governed companies with no tax determined yet (counts only; org admins and finance approvers). */
export const getHeldInvoicesReport = () => api.get(`${T}/reports/held-invoices`);

// ── India supply evidence and the SEZ answer (org admin, finance approver) ──
export const getIndiaNotices = () => api.get(`${T}/india-notices`);
export const listIndiaEvidence = (params) => api.get(`${T}/india-evidence`, { params });
export const createIndiaEvidence = (body) => api.post(`${T}/india-evidence`, body);
export const getCustomerSez = (customerId) => api.get(`${T}/customers/${customerId}/india-sez`);
export const setCustomerSez = (customerId, isSez) => api.put(`${T}/customers/${customerId}/india-sez`, { is_sez: isSez });

// ── Finance Approver checks (15 Dec 2026) ──────────────────────────────
export const listFinanceApprovals = ({ state } = {}) => api.get(`${T}/finance-approvals`, { params: { state } });
export const decideFinanceApproval = (id, approve, body = {}) => api.post(`${T}/finance-approvals/${id}/${approve ? "approve" : "reject"}`, body);
export const decideRegistrationCheck = (id, approve, body = {}) => api.post(`${T}/registrations/${id}/check/${approve ? "approve" : "reject"}`, body);
export const decideActivationCheck = (id, approve, body = {}) => api.post(`${T}/activations/${id}/check/${approve ? "approve" : "reject"}`, body);

// ── Legacy -> governed migration for one seller (17 Dec 2026; behind the flag: a 403 means it is not switched on) ──
const M = `${T}/regime-migrations`;
export const getMigrationReadiness = (id, effective_date) => api.get(`${M}/readiness/${id}`, { params: effective_date ? { effective_date } : {} });
export const runMigrationDryRun = (id) => api.post(`${M}/dry-run/${id}`);
export const listMigrations = (seller_entity_id) => api.get(M, { params: { seller_entity_id } });
export const requestMigration = (body) => api.post(M, body);
export const decideMigration = (id, approve, body = {}) => api.post(`${M}/${id}/${approve ? "approve" : "reject"}`, body);
export const rollBackMigration = (id, reason) => api.post(`${M}/${id}/rollback`, { reason });
export const cancelMigration = (id, reason) => api.post(`${M}/${id}/cancel`, { reason });

// ── UK Part D, D3 and D4: Set up a country (each call goes through the existing approvals) ──
const CS = `${T}/country-setup`;
export const listSetupCountries = () => api.get(`${CS}/countries`);
export const getCountrySetup = (country, seller_entity_id) =>
  api.get(`${CS}/${country}`, { params: seller_entity_id ? { seller_entity_id } : {} });
/** Item 225: asks Zoiko to open the move to automatic tax for this organization. It opens nothing by itself. */
export const askToOpenSetup = (reason) => api.post("/api/v1/tax/country-setup/ask-to-open", { reason });
export const recordSetupRegistration = (country, body) => api.post(`${CS}/${country}/registration`, body);
export const requestSetupSaleTypes = (country, body) => api.post(`${CS}/${country}/activations`, body);
export const listSetupTaxCodes = () => api.get(`${CS}/tax-codes`);
/** One request for the Finance Approver (item 388); `entityId`: the company being set up, so the approver sees its name. */
export const proposeSetupProducts = (items, entityId) => api.post(`${CS}/products`, { items, ...(entityId ? { seller_entity_id: Number(entityId) } : {}) });
export const confirmSetupCustomers = (items) => api.post(`${CS}/customers`, { items });
export const setEntityNumbering = (entityId, body) => api.put(`${T}/legal-entities/${entityId}/numbering`, body);
