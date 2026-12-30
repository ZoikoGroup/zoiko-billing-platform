export const ROLES = {
  SUPER_ADMIN: "super_admin",
  ORG_ADMIN: "org_admin",
  BILLING_ADMIN: "billing_admin",
  FINANCE_APPROVER: "finance_approver",
  AUDITOR: "auditor",
};

export const ROLE_LABELS = {
  [ROLES.SUPER_ADMIN]: "Super Admin",
  [ROLES.ORG_ADMIN]: "Organization Admin",
  [ROLES.BILLING_ADMIN]: "Billing Admin",
  [ROLES.FINANCE_APPROVER]: "Finance Approver",
  [ROLES.AUDITOR]: "Auditor",
};

// One line per tenant role, shown in the role picker (mirrors GET /api/auth/admin/users/approver-status).
export const ROLE_DESCRIPTIONS = {
  [ROLES.ORG_ADMIN]: "Runs the organization: users, settings, tax setup and payments. Makes changes that a Finance Approver checks.",
  [ROLES.BILLING_ADMIN]: "Day-to-day invoicing: customers, products, quotes, invoices, credit and debit notes. Cannot approve.",
  [ROLES.FINANCE_APPROVER]: "The organization's second pair of eyes: approves credit notes, refunds, write-offs, tax changes, debit notes, export setup and period close. Cannot create or edit billing documents.",
  [ROLES.AUDITOR]: "Read-only access for review. Cannot change or approve anything.",
};

export const ROLE_DEFAULT_REDIRECT = {
  [ROLES.SUPER_ADMIN]: "/dashboard",
  [ROLES.ORG_ADMIN]: "/organization-admin/dashboard",
  [ROLES.BILLING_ADMIN]: "/billing/workspace/dashboard",
  [ROLES.FINANCE_APPROVER]: "/billing/approvals",   // their own inbox, not the dashboard with creation buttons
  [ROLES.AUDITOR]: "/billing",
};

export const VALID_ROLES = Object.values(ROLES);

// What a Finance Approver may open (16 Dec 2026): the inbox, finance controls, and the read-only money and tax screens.
// Anything that creates or edits is not on the list (the server refuses it as well). Matched by the start of the path.
export const FINANCE_APPROVER_ALLOWED_PREFIXES = [
  "/billing/my-actions", "/billing/approvals", "/billing/finance", "/billing/customers", "/billing/invoices", "/billing/credit-notes",
  "/billing/debit-notes", "/billing/invoicing/reports", "/billing/payments", "/billing/refunds", "/billing/write-offs",
  "/billing/credits", "/billing/disputes", "/billing/tax/dashboard", "/billing/tax/exceptions", "/billing/tax/governance", "/billing/tax/reports",
  "/billing/reports", "/billing/workspace/dashboard", "/billing/workspace/notifications", "/billing/workspace/help",
];
export const FINANCE_APPROVER_DENIED_SEGMENTS = ["create", "new", "edit", "settings", "profitability", "stripe-connect", "import"];

// Subscriptions are read-only for a Finance Approver (decision of 16 Dec 2026): the list and one subscription's detail.
// Plans, dashboard, reports and schedules are not on their menu; Payment settings stay with the Org Admin.
const SUBSCRIPTIONS_ROOT = "/billing/subscriptions";

export function financeApproverMayOpen(pathname) {
  const path = String(pathname || "").split("?")[0].replace(/\/+$/, "");
  if (path === "/billing") return true;
  if (path === SUBSCRIPTIONS_ROOT) return true;
  if (path.startsWith(`${SUBSCRIPTIONS_ROOT}/`)) return /^\d+$/.test(path.slice(SUBSCRIPTIONS_ROOT.length + 1));
  if (path.split("/").some((seg) => FINANCE_APPROVER_DENIED_SEGMENTS.includes(seg))) return false;
  return FINANCE_APPROVER_ALLOWED_PREFIXES.some((p) => path === p || path.startsWith(`${p}/`));
}

/** May this role follow a link? Only a Finance Approver's pages are limited here; the route guard uses the same list. */
export const mayFollowLink = (role, href) => role !== ROLES.FINANCE_APPROVER || !href || financeApproverMayOpen(href)
  || /^\/organization-admin\/(accounting-export|payout-reconciliation)(\/|\?|$)/.test(href);

// ── Platform roles (super_admin sub-roles, Phase 3B/4) ──────────────────────
// Client-side MIRROR of backend app/core/capabilities.py. Used only to avoid
// firing requests the server will certainly deny (403 noise); the backend
// remains the single source of authorization truth.
// A NULL/unset platform role grants NOTHING on the backend (GOV-01), so only an
// explicit platform_administrator is treated as full access here.
const NULL_LIKE = ["platform_administrator"];

// A Zoiko user may hold several platform roles (21 Dec 2026). The API returns platform_roles (all) and platform_role
// (primary); every check below accepts one role or a list and passes when ANY held role is allowed.
export function platformRolesOf(user) {
  if (Array.isArray(user?.platform_roles) && user.platform_roles.length) return user.platform_roles;
  return user?.platform_role ? [user.platform_role] : [];
}

export function hasAnyPlatformRole(held, allowed) {
  const list = Array.isArray(held) ? held : held ? [held] : [];
  return list.some((r) => allowed.includes(r));
}

export const PLATFORM_ROLE_LABELS = {
  platform_administrator: "Platform Administrator",
  support_operator: "Support Operator",
  security_operator: "Security Operator",
  reliability_operator: "Reliability Operator",
  auditor: "Auditor",
  finance_readonly: "Finance (Read-Only)",
  // ZB-TAX-ARCH-001 Phase 1: tax reference registry maker / checker. Never
  // implied by platform_administrator on the backend.
  tax_reviewer: "Tax Reviewer",
  tax_publisher: "Tax Publisher",
  // P0-9 / P0-10: explicit-only platform roles.
  tenant_tax_approver: "Tenant Tax Approver",
  release_signatory: "Release Signatory",
};

const RELIABILITY_READ_ROLES = ["reliability_operator", "security_operator", "auditor", "support_operator"];
// For the "no access" notice: every role that opens a page guarded by reliability.read or triage.read (the same people).
export const OPERATIONS_READERS = [...NULL_LIKE, ...RELIABILITY_READ_ROLES];

export function canReadReliabilityTelemetry(platformRole) {
  return hasAnyPlatformRole(platformRole, NULL_LIKE) || hasAnyPlatformRole(platformRole, RELIABILITY_READ_ROLES);
}

// Mirrors backend capabilities.py's platform_config.read role set (support_operator,
// security_operator, reliability_operator, auditor) — used only to avoid firing a
// request the server will certainly deny; the backend remains the source of truth.
const CONFIGURATION_READ_ROLES = ["support_operator", "security_operator", "reliability_operator", "auditor"];

export function canReadConfiguration(platformRole) {
  return hasAnyPlatformRole(platformRole, NULL_LIKE) || hasAnyPlatformRole(platformRole, CONFIGURATION_READ_ROLES);
}

// Mirrors backend capabilities.py's Plane 1 commercial-billing capability map
// (commercial_quote.write / commercial_quote.approve / commercial_payment.write /
// commercial_financial.read / commercial_financial.write /
// commercial_evaluation_program.write) — client-side hint only, the backend's
// require_capability dependency remains the real gate.
const COMMERCIAL_QUOTE_WRITE_ROLES = ["support_operator"];
const COMMERCIAL_QUOTE_APPROVE_ROLES = ["auditor"];
const COMMERCIAL_PAYMENT_WRITE_ROLES = ["security_operator"];
const COMMERCIAL_FINANCIAL_READ_ROLES = ["auditor", "finance_readonly"];
const COMMERCIAL_FINANCIAL_WRITE_ROLES = ["security_operator"];
// commercial_evaluation_program.write has no explicit role set on the
// backend (platform_administrator only) — NULL_LIKE already covers that.

export function canWriteCommercialQuote(platformRole) {
  return hasAnyPlatformRole(platformRole, NULL_LIKE) || hasAnyPlatformRole(platformRole, COMMERCIAL_QUOTE_WRITE_ROLES);
}

export function canApproveCommercialQuote(platformRole) {
  return hasAnyPlatformRole(platformRole, NULL_LIKE) || hasAnyPlatformRole(platformRole, COMMERCIAL_QUOTE_APPROVE_ROLES);
}

export function canWriteCommercialPayment(platformRole) {
  return hasAnyPlatformRole(platformRole, NULL_LIKE) || hasAnyPlatformRole(platformRole, COMMERCIAL_PAYMENT_WRITE_ROLES);
}

// Read-only Plane 1 financial views (invoice/quote/payment lists and detail).
export function canReadCommercialFinancial(platformRole) {
  return hasAnyPlatformRole(platformRole, NULL_LIKE) || hasAnyPlatformRole(platformRole, COMMERCIAL_FINANCIAL_READ_ROLES);
}

// Mutating Plane 1 invoice actions (create/add-item/finalize/void/send) —
// gated by commercial_financial.write on the backend.
export function canWriteCommercialFinancial(platformRole) {
  return hasAnyPlatformRole(platformRole, NULL_LIKE) || hasAnyPlatformRole(platformRole, COMMERCIAL_FINANCIAL_WRITE_ROLES);
}

// Creating/activating a Plane 1 evaluation (trial) program — platform_administrator only.
export function canWriteEvaluationProgram(platformRole) {
  return hasAnyPlatformRole(platformRole, NULL_LIKE);
}

// ── Privileged tenant support capabilities (ZB-SEC-PRIV-001) ───────────────
// Mirrors backend app/core/capabilities.py.
// tenant_support.approve: platform_administrator, security_operator
// tenant_support.request / activate / exit: support_operator (+ platform_administrator implicitly)
// Every role that opens at least one Support Access tab (request, live sessions, break-glass, reviews), for its "no access" notice.
export const TENANT_SUPPORT_ROLES = ["platform_administrator", "support_operator", "security_operator", "auditor"];
export function canRequestTenantSupport(platformRole) {
  return hasAnyPlatformRole(platformRole, ["platform_administrator", "support_operator"]);
}

export function canApproveTenantSupport(platformRole) {
  return hasAnyPlatformRole(platformRole, ["platform_administrator", "security_operator"]);
}

// tenant_support.revoke: platform_administrator, security_operator
export function canRevokeTenantSupport(platformRole) {
  return hasAnyPlatformRole(platformRole, ["platform_administrator", "security_operator"]);
}

// tenant_support.break_glass: SECURITY_OPERATOR only (in EXPLICIT_ONLY_CAPABILITIES)
export function canBreakGlass(platformRole) {
  return hasAnyPlatformRole(platformRole, ["security_operator"]);
}

// tenant_support.review_break_glass: platform_administrator, security_operator, auditor
export function canReviewBreakGlass(platformRole) {
  return hasAnyPlatformRole(platformRole, ["platform_administrator", "security_operator", "auditor"]);
}

// R2-1: plain-language description of every platform role, shown on the Platform
// Roles screen. Client-side copy only; capabilities.py is the authority.
export const PLATFORM_ROLE_DESCRIPTIONS = {
  platform_administrator: "Runs the platform: users, organizations, plans and configuration. Is the only role that assigns platform roles. Holds no tax approval or release powers.",
  support_operator: "Helps customers: support access sessions and commercial quotes. No financial or tax approvals.",
  security_operator: "Security and payment controls: payment writes, financial writes and security settings.",
  reliability_operator: "Keeps the platform healthy: reliability telemetry, configuration reads and the webhook inbox with replay.",
  auditor: "Read-only oversight: audit logs, evidence and commercial approvals. Can read the tax compliance dashboard and the certification register, never change them.",
  finance_readonly: "Read-only view of platform financial data. Cannot change anything.",
  tax_reviewer: "Tax maker: drafts and submits changes to the global tax registry (rates, rules, market availability). Cannot approve their own work.",
  tax_publisher: "Tax checker: approves and publishes tax registry changes, and reads the compliance dashboard and certification register. Cannot author the changes they approve.",
  tenant_tax_approver: "Approves or rejects organizations' tax activations and regime changes from a redacted view. Needs MFA for every decision. Cannot be assigned to yourself.",
  release_signatory: "Signs the release gates (G1 to G8) assigned to them in Certification & Release, registers release scopes and switches capability flags. Signs only the gates ticked for them below.",
};

// Pairs one user may not hold together (mirrors platform_role_service.ROLE_CONFLICTS; the server enforces it).
export const PLATFORM_ROLE_CONFLICTS = [
  {
    roles: ["tax_reviewer", "tax_publisher"],
    reason: "A tax reviewer proposes rates and a tax publisher approves them. One person holding both could propose and publish the same rate, so the two roles can never sit on the same user.",
  },
];

export function conflictingRolesOf(selected, conflicts = PLATFORM_ROLE_CONFLICTS) {
  const out = {};
  for (const c of conflicts) {
    const [a, b] = c.roles;
    if (selected.includes(a)) out[b] = { with: a, reason: c.reason };
    if (selected.includes(b)) out[a] = { with: b, reason: c.reason };
  }
  return out;
}

export const SENSITIVE_PLATFORM_ROLES = ["tenant_tax_approver", "tax_publisher", "release_signatory"];
// Roles nobody may give to themselves (the server refuses it: platform_role_service.SELF_ASSIGN_REFUSED). Wider than the MFA list above.
export const TAX_PLATFORM_ROLES = ["tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory"];   // never self-granted, not even by the owner
export const SELF_ASSIGN_REFUSED_ROLES = [...SENSITIVE_PLATFORM_ROLES, "tax_reviewer", "platform_administrator", "security_operator", "support_operator"];

export const RELEASE_GATES = [
  ["G1", "Legal"], ["G2", "Finance"], ["G3", "Tax Lead"], ["G4", "Engineering + QA"],
  ["G5", "Security"], ["G6", "Operations"], ["G7", "Procurement"], ["G8", "CTO + Release Manager"],
];

// platform_role.manage has an empty role set on the backend: only an explicit
// platform_administrator holds it (convenience gate; the backend decides).
export const PLATFORM_ROLE_MANAGERS = ["platform_administrator"];
export function canManagePlatformRoles(platformRole) {
  return hasAnyPlatformRole(platformRole, PLATFORM_ROLE_MANAGERS);
}
