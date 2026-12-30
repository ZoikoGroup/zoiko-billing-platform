import { api } from "./api";

/** The first Org Admin of an organization made in Super Admin (item 278). The server only lets staff invite Org Admins. */
export const inviteOrgAdmin = (organizationId, { email, first_name, last_name }) =>
  api.post("/api/super-admin/users/invite", { organization_id: Number(organizationId), email, first_name, last_name, role: "org_admin", send_invite: true });
export const resendOrgAdminInvite = (userId) => api.post(`/api/super-admin/users/${userId}/resend-invite`, {});
