import { api } from "./api";

/**
 * Approvals inbox, tenant period close and approval limits (16 Dec 2026). The server scopes every call to the signed-in
 * user's organization and decides who may do what; these functions only carry the requests.
 */
const A = "/api/v1/approvals";
const F = "/api/v1/finance";

export const listApprovals = ({ tab, mine } = {}) =>
  api.get(A, { params: { ...(tab && tab !== "all" ? { tab } : {}), ...(mine ? { mine: true } : {}) } });
/** Decided items (approved / rejected / expired) with who decided, when and why; `mine` = only my requests (server-side). */
export const listApprovalHistory = ({ tab, mine } = {}) =>
  api.get(`${A}/history`, { params: { ...(tab && tab !== "all" ? { tab } : {}), ...(mine ? { mine: true } : {}) } });
export const getApprovalCounts = () => api.get(`${A}/counts`);
/** After a decision the sidebar number is read again at once, not a minute later (item 124). */
export const APPROVALS_CHANGED = "zoiko:approvals-changed";
const announce = (result) => { window.dispatchEvent(new Event(APPROVALS_CHANGED)); return result; };
export const approveItem = (type, id, body = {}) => api.post(`${A}/${type}/${id}/approve`, body).then(announce);
/** `lines`: only these products of a tax code request (item 389). */
export const rejectItem = (type, id, reason, version, lines) => api.post(`${A}/${type}/${id}/reject`, { reason, version, ...(lines ? { lines } : {}) }).then(announce);

export const listPeriodCloses = () => api.get(`${F}/period-close`);
export const previewPeriodClose = (period) => api.get(`${F}/period-close/preview`, { params: { period } });
export const requestPeriodClose = (body) => api.post(`${F}/period-close`, body);
export const requestPeriodReopen = (id, reason) => api.post(`${F}/period-close/${id}/reopen`, { reason });

export const listApprovalLimits = () => api.get(`${F}/approval-limits`);
export const proposeApprovalLimit = (body) => api.post(`${F}/approval-limits`, body);

export const getDateRedirect = (type, id) => api.get(`${F}/date-redirect/${type}/${id}`);
