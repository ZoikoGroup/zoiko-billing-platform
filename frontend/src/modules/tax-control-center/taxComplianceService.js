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

