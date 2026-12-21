import { api } from "./api";

/* R2-1: Super Admin platform role assignment. The backend (platform_role.manage,
 * MFA step-up for tax roles, self-assignment and last-approver guards) is the
 * authority; these are thin calls. */
const base = (userId) => `/api/super-admin/users/${userId}/platform-role`;

export const listPlatformUsers = () =>
  api.get("/api/super-admin/users", { params: { role: "super_admin", limit: 200 } });

export const getPlatformRole = (userId) => api.get(base(userId));

// `body` may carry gates, reason and an MFA factor ({ code } or { recovery_code }).
// All of a user's roles in one call (several allowed; the server refuses conflicting pairs).
export const setPlatformRoles = (userId, roles, body = {}) =>
  api.put(`/api/super-admin/users/${userId}/platform-roles`, { roles, ...body });

export const setPlatformRole = (userId, platformRole, body = {}) =>
  api.put(base(userId), body, { params: { platform_role: platformRole } });
