import { api } from "./api";
import { APPROVALS_CHANGED } from "./approvalsService";

/** My work (items 294, 299, 301): the Finance Approver's live inbox, what others have, and their last decisions. */
const A = "/api/v1/approvals";
export const getMyWork = () => api.get(`${A}/my-work`);
/** Several unflagged requests of one kind, one reason. The server approves and records each on its own, or says why not. */
export const approveTogether = (items, reason) =>
  api.post(`${A}/approve-together`, { reason, items: items.map((i) => ({ type: i.type, id: i.id, version: i.version })) })
    .then((result) => { window.dispatchEvent(new Event(APPROVALS_CHANGED)); return result; });
