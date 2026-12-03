import { api } from "../../service/api";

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
  const path = item.kind === "activation" ? "activations" : "regime-changes";
  return api.post(`${TAX}/${path}/${item.id}/${approve ? "approve" : "reject"}`, body);
};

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
