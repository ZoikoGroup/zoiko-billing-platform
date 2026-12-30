import { api } from "./api";

/** An Org Admin added by Zoiko (items 278 and 332). The server only lets staff invite Org Admins. `handover_from`: the Org Admins the new one takes over from. */
export const inviteOrgAdmin = (organizationId, { email, first_name, last_name, handover_from = [] }) =>
  api.post("/api/super-admin/users/invite", { organization_id: Number(organizationId), email, first_name, last_name, role: "org_admin", send_invite: true, ...(handover_from.length ? { handover_from } : {}) });
export const resendOrgAdminInvite = (userId) => api.post(`/api/super-admin/users/${userId}/resend-invite`, {});
/** Item 336, staff only. The email goes in the body, never in a link. */
export const checkEmailUse = (email, organizationId) =>
  api.post("/api/super-admin/users/email-use", { email, organization_id: organizationId ? Number(organizationId) : null });
export const releaseEmail = (userId, reason) => api.post(`/api/super-admin/users/${userId}/release-email`, { reason, confirm: true });
export const deactivateOrgAdmin = (userId, reason) => api.put(`/api/super-admin/users/${userId}/status`, { is_active: false, reason });
