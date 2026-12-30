import { api } from "./api";
import { APPROVALS_CHANGED } from "./approvalsService";

/** My actions (items 221 to 224 and 235, 29 Dec 2026): what the signed-in person can decide or must do next. Read-only. */
const TENANT = "/api/v1/my-actions";
const STAFF = "/api/super-admin/my-actions";
const base = (role) => (role === "super_admin" ? STAFF : TENANT);
/** Who has the page: the organization's Org Admin and Finance Approver, and Zoiko's staff. The server refuses the rest. */
export const hasMyActions = (role) => ["super_admin", "org_admin", "finance_approver"].includes(role);
export const myActionsPath = (role) => (role === "super_admin" ? "/super-admin/my-actions" : role === "finance_approver" ? "/billing/my-work" : "/billing/my-actions");

export const getMyActions = (role) => api.get(base(role));
/** After a request: {text: "Sent to info@example.com and 1 other", link}. A failed read never hides that the request went. */
export const sentTo = (role, key) => Promise.resolve().then(() => api.get(`${base(role)}/sent-to`, { params: { key } })).catch(() => null);

/** Tell every count and list on the screen that something was decided or sent. */
export const actionsChanged = () => window.dispatchEvent(new Event(APPROVALS_CHANGED));
