import { api } from "./api";

export const listUsers = ({ search = "", skip = 0, limit = 50 } = {}) =>
  api.get("/api/auth/admin/users", { params: { search, skip, limit } });

export const getUserSummary = () => api.get("/api/auth/admin/users/summary");

// Role descriptions for the picker, and whether approvals will go to Zoiko (one admin and no Finance Approver).
export const getApproverStatus = () => api.get("/api/auth/admin/users/approver-status");

export const inviteUser = (data) => api.post("/api/auth/admin/users", data);

export const updateUser = (id, data) => api.put(`/api/auth/admin/users/${id}`, data);

export const deactivateUser = (id) => api.delete(`/api/auth/admin/users/${id}`);

export const revokeInvite = (id) => api.post(`/api/auth/admin/users/${id}/revoke-invite`);

export const resendInvite = (id) => api.post(`/api/auth/admin/users/${id}/resend-invite`);
