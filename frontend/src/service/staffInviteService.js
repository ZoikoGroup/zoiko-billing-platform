import { api } from "./api";

/* Invite Zoiko staff (22 Dec 2026). The backend is the authority: allow-listed domains, the role conflict matrix,
 * a different administrator to approve, MFA on approval. */
const B = "/api/super-admin/staff-invites";

export const getStaffInviteConfig = () => api.get(`${B}/config`);
export const listStaffInvites = (status) => api.get(B, { params: status ? { status } : {} });
export const requestStaffInvite = (body) => api.post(B, body);
// `body` carries an optional reason and the MFA factor ({ code } or { recovery_code }).
export const approveStaffInvite = (id, body = {}) => api.post(`${B}/${id}/approve`, body);
export const rejectStaffInvite = (id, reason) => api.post(`${B}/${id}/reject`, { reason });
export const withdrawStaffInvite = (id) => api.post(`${B}/${id}/withdraw`);
export const resendStaffInvite = (id) => api.post(`${B}/${id}/resend`);
// One-time links to hand over privately (24 h, single use). The response carries the link ONCE; the server never shows it again.
export const createStaffSetupLink = (userId) => api.post(`${B}/staff/${userId}/setup-link`);
// The name shown for a staff member; the email never changes. Written to the audit log.
export const setStaffDisplayName = (userId, body) => api.put(`${B}/staff/${userId}/display-name`, body);
export const copyStaffInviteLink = (inviteId) => api.post(`${B}/${inviteId}/copy-link`);
// The existing endpoint; a reason is required.
export const setStaffActive = (userId, isActive, reason) =>
  api.put(`/api/super-admin/users/${userId}/status`, { is_active: isActive, reason });

// Read-only: why the owner can or cannot approve their own items (a staff session is required; the owner email is never returned).
export const getApprovalReadiness = () => api.get("/api/super-admin/approvals/readiness");
