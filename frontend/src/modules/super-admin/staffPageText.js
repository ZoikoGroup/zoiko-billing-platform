// Zoiko staff page (24 Dec 2026 redesign): wording and small pure helpers, kept apart so they are unit-tested on their own.
// The server stays the authority for every rule (allowed domains, role conflicts, maker != checker, last-holder guards).

export const ROLE_GROUPS = [
  { key: "administration", title: "Administration", roles: ["platform_administrator"] },
  { key: "operations", title: "Operations", roles: ["support_operator", "security_operator", "reliability_operator", "auditor", "finance_readonly"] },
  { key: "tax", title: "Tax", roles: ["tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory"] },
];

// One line each for the invite panel; the Platform Roles page keeps the full descriptions.
export const ROLE_SHORT = {
  platform_administrator: "Runs users, organizations, plans and settings, and assigns platform roles.",
  support_operator: "Helps customers: support access sessions and quotes.",
  security_operator: "Payment and security controls.",
  reliability_operator: "Platform health, configuration reads and webhook replay.",
  auditor: "Read-only oversight: audit logs and evidence.",
  finance_readonly: "Read-only view of platform financial data.",
  tax_reviewer: "Drafts tax registry changes. Cannot approve them.",
  tax_publisher: "Approves and publishes tax registry changes. Cannot author them.",
  tenant_tax_approver: "Decides organizations' tax activations, with MFA each time.",
  release_signatory: "Signs the release gates assigned to them.",
};

/** The groups with only the roles the server offers; any role not in a group goes to "Other" so nothing is hidden. */
export function groupRoles(offered = []) {
  const known = new Set(ROLE_GROUPS.flatMap((g) => g.roles));
  const groups = ROLE_GROUPS.map((g) => ({ ...g, roles: g.roles.filter((r) => offered.includes(r)) })).filter((g) => g.roles.length);
  const other = offered.filter((r) => !known.has(r));
  return other.length ? [...groups, { key: "other", title: "Other", roles: other }] : groups;
}

/** The same order on every row, whatever order the roles were given in (28 Dec 2026, item 52). */
export function orderRoles(roles = []) {
  return groupRoles(roles).flatMap((g) => g.roles);
}

// Names an account is created with, that say nothing about who it is (item 53).
const GENERIC_NAMES = ["platform admin", "platform administrator", "super admin", "super administrator", "admin", "admin user", "administrator", "zoiko admin"];
export function isGenericName(name) {
  return GENERIC_NAMES.includes(String(name || "").trim().toLowerCase().replace(/\s+/g, " "));
}

/** What to show for a staff member: { main, sub }. The email leads when the name is missing or generic. */
export function staffIdentity(user) {
  const name = [user?.first_name, user?.last_name].filter(Boolean).join(" ").trim() || String(user?.name || "").trim();
  const email = user?.email || "";
  if (!name) return { main: email, sub: null };
  return isGenericName(name) ? { main: email || name, sub: email ? name : null } : { main: name, sub: email };
}

/** The password link an administrator may copy for this account, or null. Only for an account that never set a password or
 * whose reset is pending (item 54): an account that signs in is never offered one. */
export function passwordLinkLabel(user) {
  const state = user?.password_state || (accountStatus(user).key === "invited" ? "never_set" : "set");
  if (state === "never_set") return "Copy password setup link";
  if (state === "reset_pending") return "Copy a new password reset link";
  return null;
}

export const PENDING = "pending";
export const APPROVED = "approved";
export const CLOSED_STATUSES = ["withdrawn", "rejected", "expired", "cancelled"];
export const INVITE_STATUS_LABEL = {
  pending: "Waiting for approval", approved: "Approved", rejected: "Rejected", withdrawn: "Withdrawn", expired: "Expired", cancelled: "Cancelled",
};

/** "pending" | "approved" | "closed" for the Invitations tabs. */
export function inviteTab(invite) {
  if (invite?.status === PENDING) return "pending";
  if (invite?.status === APPROVED) return "approved";
  return "closed";
}

/** Account status for the badge: Active / Invited / Deactivated (and Locked when the server says so). */
export function accountStatus(user) {
  if (user?.is_active === false || user?.derived_status === "suspended") return { key: "deactivated", label: "Deactivated", tone: "neutral" };
  if (user?.derived_status === "locked") return { key: "locked", label: "Locked", tone: "red" };
  if (user?.derived_status === "invited" || user?.is_verified === false) return { key: "invited", label: "Invited", tone: "amber" };
  return { key: "active", label: "Active", tone: "green" };
}

export function displayName(user) {
  const name = [user?.first_name, user?.last_name].filter(Boolean).join(" ").trim();
  return name || user?.email || "";
}

export function initialsOf(user) {
  const first = (user?.first_name || "").trim(), last = (user?.last_name || "").trim();
  if (first || last) return `${first.charAt(0)}${last.charAt(0)}`.toUpperCase() || "?";
  return (user?.email || "?").charAt(0).toUpperCase();
}

const asDate = (value) => {
  if (!value) return null;
  // The API sends naive UTC timestamps; read them as UTC.
  const text = typeof value === "string" && !/[zZ]|[+-]\d{2}:?\d{2}$/.test(value) ? `${value}Z` : value;
  const d = new Date(text);
  return Number.isNaN(d.getTime()) ? null : d;
};

/** "Just now", "5m ago", "2h ago", "3d ago", then a date. Null is "Never" (shown honestly, never guessed). */
export function lastSignIn(value, now = Date.now()) {
  const d = asDate(value);
  if (!d) return "Never";
  const seconds = Math.max(0, Math.round((now - d.getTime()) / 1000));
  if (seconds < 60) return "Just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  if (seconds < 86400 * 30) return `${Math.floor(seconds / 86400)}d ago`;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

export function exactTime(value) {
  const d = asDate(value);
  return d ? `${d.toISOString().slice(0, 16).replace("T", " ")} UTC` : "Never signed in";
}

const holdsAdmin = (u) => (u?.platform_roles || []).includes("platform_administrator") || u?.platform_role === "platform_administrator";
export const isActiveAdmin = (u) => holdsAdmin(u) && u?.is_active !== false;

/** The warning for deactivating `target`: set when it would leave fewer than 2 active Platform Administrators. */
export function adminShortfallWarning(target, staff = []) {
  if (!isActiveAdmin(target)) return null;
  const left = staff.filter((u) => u.id !== target.id && isActiveAdmin(u)).length;
  if (left >= 2) return null;
  const who = left === 1 ? "only 1 active Platform Administrator" : "no active Platform Administrator";
  return `This would leave ${who}. Invitations and role changes need a second Platform Administrator to approve them.`;
}

/** The domain-hint line, and whether the typed address is outside the allowed list (a hint only: the server decides). */
export function domainHint(allowed = []) {
  return allowed.length ? `Use a company address: ${allowed.map((d) => `@${d}`).join(", ")}` : "No company email domain is configured.";
}
export function outsideAllowedDomains(email, allowed = []) {
  const at = (email || "").trim().toLowerCase().split("@");
  if (at.length !== 2 || !at[1] || !allowed.length) return false;
  return !allowed.map((d) => d.toLowerCase()).includes(at[1]);
}

export const DEACTIVATE_MIN_REASON = 10;
export const REJECT_MIN_REASON = 5;      // the server's own minimum for a rejection
export const INVITE_MIN_REASON = 10;
export const APPROVAL_NOTE = "Another Platform Administrator must approve before the email is sent.";
