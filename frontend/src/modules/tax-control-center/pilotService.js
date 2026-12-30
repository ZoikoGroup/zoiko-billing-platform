import { api } from "../../service/api";

const B = "/api/v1/super-admin/tax-certification";
// Pilot readiness (Part C). Read-only calls; the allow-list signatures are API actions with MFA step-up.
export const getReadiness = (country) => api.get(`${B}/pilot/${encodeURIComponent(country)}/readiness`);
export const getPilotTenants = () => api.get(`${B}/pilot/tenants`);
/** Item 229: name (release signatory), sign (two people, each with a code) and remove a pilot company. */
export const listPilotOrganizations = () => api.get(`${B}/pilot/organizations`);
export const addPilot = (scopeId, body) => api.post(`${B}/scopes/${encodeURIComponent(scopeId)}/pilot-tenants`, body);
export const signPilot = (id, role, body = {}) => api.post(`${B}/pilot-tenants/${id}/sign-${role}`, body);
export const removePilot = (id, reason) => api.post(`${B}/pilot-tenants/${id}/revoke`, { reason });
export const getPilotReconciliations = () => api.get(`${B}/pilot/reconciliations`);
export const getFilingPreview = (scopeId, start, end) =>
  api.get(`${B}/scopes/${encodeURIComponent(scopeId)}/filing-preview?period_start=${encodeURIComponent(start)}&period_end=${encodeURIComponent(end)}`);
/** Item 192: one step of the tenant test, as a note in the audit log. Returns the whole tenant test. */
export const tickTenantTest = (country, step, done, note) =>
  api.post(`${B}/pilot/${encodeURIComponent(country)}/tenant-test/${encodeURIComponent(step)}`, { done, ...(note ? { note } : {}) });
