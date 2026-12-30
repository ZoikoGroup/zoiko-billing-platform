import { API_BASE_URL, api, getAccessToken } from "../../service/api";

/**
 * Super Admin "Tax & Compliance" extras (P0-9, P0-10). The backend is the
 * authority for every capability check; the screens only mirror it.
 *
 *  - Tenant approvals: a redacted inbox for the Tenant Tax Approver. Decisions
 *    go to the tax router (the organization comes from the proposal record).
 *  - Compliance dashboard: counts only.
 *  - Certification & Release: scopes, G1-G8 gates, flags, signatories.
 */
const SA = "/api/v1/super-admin";
const TAX = "/api/v1/tax";
const CERT = `${SA}/tax-certification`;

// ── Tenant approvals (tenant_tax_approver) ──────────────────────────────
export const listTenantApprovals = () => api.get(`${SA}/tenant-tax-approvals`);

export const decideTenantProposal = (item, approve, body = {}) => {
  const path = { activation: "activations", regime_change: "regime-changes", legal_basis: "legal-bases", einvoice_obligation: "einvoice-obligations" }[item.kind];
  return api.post(`${TAX}/${path}/${item.id}/${approve ? "approve" : "reject"}`, body);
};

// Item 231: a company's sale types and its move on one screen; each part is checked and recorded on its own.
export const listTenantBundles = () => api.get(`${SA}/tenant-tax-approvals/bundles`);
export const decideTenantBundle = (entityId, body) => api.post(`${SA}/tenant-tax-approvals/bundles/${entityId}/decide`, body);
// Item 232: what policy approved, and taking one back.
export const listPolicyApprovals = () => api.get(`${SA}/tenant-tax-approvals/by-policy`);
export const reversePolicyApproval = (id, body) => api.post(`${SA}/tenant-tax-approvals/by-policy/${id}/reverse`, body);

// D-R2-b: view-only evidence of a PENDING proposal; every call is audited server side.
export const getTenantEvidenceReference = (item) => api.get(`${SA}/tenant-tax-approvals/${item.kind}/${item.id}/evidence`);

export async function openTenantEvidenceDocument(item, source) {
  const query = source ? `?source=${encodeURIComponent(source)}` : "";
  const res = await fetch(`${API_BASE_URL}${SA}/tenant-tax-approvals/${item.kind}/${item.id}/evidence/document${query}`, {
    headers: { Authorization: `Bearer ${getAccessToken()}` },
  });
  if (!res.ok) throw new Error("The supporting document is not available (it is only shown while the proposal is pending).");
  const url = URL.createObjectURL(await res.blob());
  window.open(url, "_blank", "noopener");
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

// ── Compliance dashboard (counts only) ──────────────────────────────────
export const getComplianceDashboard = () => api.get(`${SA}/tax-compliance/dashboard`);

// ── Certification & Release ─────────────────────────────────────────────
export const listCertificationScopes = () => api.get(`${CERT}/scopes`);
export const createCertificationScope = (body) => api.post(`${CERT}/scopes`, body);
export const signCertificationGate = (scopeId, gate, body) => api.post(`${CERT}/scopes/${scopeId}/gates/${gate}/sign`, body);
export const transitionCertificationScope = (scopeId, body) => api.post(`${CERT}/scopes/${scopeId}/transition`, body);
export const setCertificationFlag = (scopeId, flag, body) => api.post(`${CERT}/scopes/${scopeId}/flags/${flag}`, body);
export const reopenCertificationScope = (scopeId, body) => api.post(`${CERT}/scopes/${scopeId}/reopen`, body);
export const listReleaseSignatories = () => api.get(`${CERT}/signatories`);
export const getEnforcementModes = () => api.get(`${CERT}/modes`);
export const setEnforcementMode = (flag, body) => api.put(`${CERT}/modes/${flag}`, body);
// R3-1: platform administrator backfill of unmatched scopes
export const listUnmatchedCertificationScopes = () => api.get(`${CERT}/backfill/unmatched`);
export const backfillCertificationIdentity = (body) => api.post(`${CERT}/backfill/identity`, body);
export const listGrandfathers = () => api.get(`${CERT}/grandfathers`);
export const requestGrandfather = (scopeId, body) => api.post(`${CERT}/scopes/${scopeId}/grandfathers`, body);
export const signGrandfather = (id, role, body = {}) => api.post(`${CERT}/grandfathers/${id}/sign-${role}`, body);
export const revokeGrandfather = (id, reason) => api.post(`${CERT}/grandfathers/${id}/revoke`, { reason });
export const assignSignatoryGates = (userId, gates) => api.put(`${CERT}/signatories/${userId}/gates`, { gates });

// ── Statutory FX policy (P1-1) ──────────────────────────────────────────
const FX = `${SA}/tax-fx`;
export const listFxPolicies = () => api.get(`${FX}/policies`);
export const createFxPolicy = (body) => api.post(`${FX}/policies`, body);
export const approveFxPolicy = (id, body = {}) => api.post(`${FX}/policies/${id}/approve`, body);
export const retireFxPolicy = (id, reason) => api.post(`${FX}/policies/${id}/retire`, { reason });
export const listFxRates = (sourceCode) => api.get(`${FX}/rates${sourceCode ? `?source_code=${encodeURIComponent(sourceCode)}` : ""}`);
export const loadFxRate = (body) => api.post(`${FX}/rates`, body);
export const getFxStatus = () => api.get(`${FX}/status`);

// ── Verification services (P1-9): on/off state and counts only ──────────
export const getVerificationStatus = () => api.get(`${SA}/tax-verification/status`);

// ── Provider adapters and the Stripe Tax comparator (P2-6): metadata and counts only ──
export const getProviderAdapterStatus = () => api.get(`${SA}/tax-providers/status`);

// ── Source licences (P2-1 / P2-2): metadata and counts only ─────────────
export const getSourceLicences = () => api.get("/api/v1/super-admin/tax-registry/source-licences");
