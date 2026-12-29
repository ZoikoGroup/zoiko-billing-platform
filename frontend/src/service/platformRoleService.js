import { api } from "./api";

/* R2-1: Super Admin platform role assignment. The backend (platform_role.manage,
 * MFA step-up for tax roles, self-assignment and last-approver guards) is the
 * authority; these are thin calls. */
const base = (userId) => `/api/super-admin/users/${userId}/platform-role`;

export const listPlatformUsers = () =>
  api.get("/api/super-admin/users", { params: { role: "super_admin", limit: 200 } });

// Who holds each role a closed page needs: [{ role, holders: ["Name (email)"] }]. Any Zoiko staff member may ask.
export const listRoleHolders = (roles) =>
  api.get("/api/super-admin/platform-role-holders", { params: { roles: roles.join(",") } });

export const getPlatformRole = (userId) => api.get(base(userId));

// `body` may carry gates, reason and an MFA factor ({ code } or { recovery_code }).
// All of a user's roles in one call (several allowed; the server refuses conflicting pairs).
export const setPlatformRoles = (userId, roles, body = {}) =>
  api.put(`/api/super-admin/users/${userId}/platform-roles`, { roles, ...body });

export const setPlatformRole = (userId, platformRole, body = {}) =>
  api.put(base(userId), body, { params: { platform_role: platformRole } });

// Held grants of sensitive platform roles (24 Dec 2026): a DIFFERENT Platform Administrator approves (with MFA) or rejects.
export const listRoleChanges = (status = "pending") =>
  api.get("/api/super-admin/platform-role-changes", { params: { status } });

// `body` may carry an MFA factor ({ code } or { recovery_code }) and a note.
export const approveRoleChange = (id, body = {}) =>
  api.post(`/api/super-admin/platform-role-changes/${id}/approve`, body);

export const rejectRoleChange = (id, reason) =>
  api.post(`/api/super-admin/platform-role-changes/${id}/reject`, { reason });

export const withdrawRoleChange = (id) =>
  api.post(`/api/super-admin/platform-role-changes/${id}/withdraw`, {});
