// Wording for held platform-role changes (24 Dec 2026). A grant of a sensitive role waits for a DIFFERENT Platform Administrator;
// the server decides what is held. These helpers only phrase what it returned.
import { PLATFORM_ROLE_LABELS } from "../../config/roles";

export const REVIEW_REJECT_MIN_REASON = 5;

// Granting one of these (or changing a release signatory's gates) waits for another Platform Administrator. Mirrors the server's
// role_change_service.APPROVAL_ROLES; every other grant and every removal applies at once.
export const APPROVAL_ROLES = [
  "platform_administrator", "tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory", "security_operator",
];

export const roleLabel = (r) => PLATFORM_ROLE_LABELS[r] || r;

const listOf = (items, last = "and") => (items.length <= 1 ? items.join("")
  : `${items.slice(0, -1).join(", ")} ${last} ${items[items.length - 1]}`);

// "Ben Staff can approve" / "Ben Staff or Cy Staff can approve" / none.
export function whoCanApprove(approvers) {
  // "Name (email)", or the email when the account has no name: two administrators named alike stay distinguishable.
  const names = (approvers || []).map((a) => a.label || (a.name && a.email && a.name !== a.email ? `${a.name} (${a.email})` : a.email || a.name)).filter(Boolean);
  if (!names.length) return "no other active Platform Administrator can approve it yet";
  return `${listOf(names, "or")} can approve`;
}

// "Adds Tax Publisher · gates G1, G3 · then removes Support Operator"
export function changeSummary(change) {
  if (!change) return "";
  const parts = [];
  if (change.grant_roles?.length) parts.push(`Adds ${listOf(change.grant_roles.map(roleLabel))}`);
  if (change.gates) parts.push(change.gates.length ? `gates ${change.gates.join(", ")}` : "no gates");
  if (change.remove_on_approval?.length) parts.push(`then removes ${listOf(change.remove_on_approval.map(roleLabel))}`);
  return parts.join(" · ");
}

// The toast after Save: saved, sent for approval, or both.
export function saveToast(email, result) {
  const pending = result?.pending;
  if (!pending) return `Roles saved for ${email}`;
  const who = whoCanApprove(pending.approvers);
  if (result.applied) {
    const held = (result.held_roles || pending.grant_roles || []).map(roleLabel);
    return `Roles saved for ${email}. ${held.length ? listOf(held) : "The gate change"} sent for approval — ${who}`;
  }
  return `Change sent for approval — ${who}`;
}
