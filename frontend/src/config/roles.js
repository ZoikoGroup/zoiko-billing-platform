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

export const ROLE_DEFAULT_REDIRECT = {
  [ROLES.SUPER_ADMIN]: "/dashboard",
  [ROLES.ORG_ADMIN]: "/organization-admin/dashboard",
  [ROLES.BILLING_ADMIN]: "/billing/workspace/dashboard",
  [ROLES.FINANCE_APPROVER]: "/billing",
  [ROLES.AUDITOR]: "/billing",
};

export const VALID_ROLES = Object.values(ROLES);

// ── Platform roles (super_admin sub-roles, Phase 3B/4) ──────────────────────
// Client-side MIRROR of backend app/core/capabilities.py. Used only to avoid
// firing requests the server will certainly deny (403 noise); the backend
// remains the single source of authorization truth.
// A NULL/unset platform role grants NOTHING on the backend (GOV-01), so only an
// explicit platform_administrator is treated as full access here.
const NULL_LIKE = ["platform_administrator"];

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

export function canReadReliabilityTelemetry(platformRole) {
  return NULL_LIKE.includes(platformRole) || RELIABILITY_READ_ROLES.includes(platformRole);
}

// Mirrors backend capabilities.py's platform_config.read role set (support_operator,
// security_operator, reliability_operator, auditor) — used only to avoid firing a
// request the server will certainly deny; the backend remains the source of truth.
const CONFIGURATION_READ_ROLES = ["support_operator", "security_operator", "reliability_operator", "auditor"];

export function canReadConfiguration(platformRole) {
  return NULL_LIKE.includes(platformRole) || CONFIGURATION_READ_ROLES.includes(platformRole);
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
  return NULL_LIKE.includes(platformRole) || COMMERCIAL_QUOTE_WRITE_ROLES.includes(platformRole);
}

export function canApproveCommercialQuote(platformRole) {
  return NULL_LIKE.includes(platformRole) || COMMERCIAL_QUOTE_APPROVE_ROLES.includes(platformRole);
}

export function canWriteCommercialPayment(platformRole) {
  return NULL_LIKE.includes(platformRole) || COMMERCIAL_PAYMENT_WRITE_ROLES.includes(platformRole);
}

// Read-only Plane 1 financial views (invoice/quote/payment lists and detail).
export function canReadCommercialFinancial(platformRole) {
  return NULL_LIKE.includes(platformRole) || COMMERCIAL_FINANCIAL_READ_ROLES.includes(platformRole);
}

// Mutating Plane 1 invoice actions (create/add-item/finalize/void/send) —
// gated by commercial_financial.write on the backend.
export function canWriteCommercialFinancial(platformRole) {
  return NULL_LIKE.includes(platformRole) || COMMERCIAL_FINANCIAL_WRITE_ROLES.includes(platformRole);
}

// Creating/activating a Plane 1 evaluation (trial) program — platform_administrator only.
export function canWriteEvaluationProgram(platformRole) {
  return NULL_LIKE.includes(platformRole);
}

// ── Privileged tenant support capabilities (ZB-SEC-PRIV-001) ───────────────
// Mirrors backend app/core/capabilities.py.
// tenant_support.approve: platform_administrator, security_operator
// tenant_support.request / activate / exit: support_operator (+ platform_administrator implicitly)
export function canRequestTenantSupport(platformRole) {
  return ["platform_administrator", "support_operator"].includes(platformRole);
}

export function canApproveTenantSupport(platformRole) {
  return ["platform_administrator", "security_operator"].includes(platformRole);
}

// tenant_support.revoke: platform_administrator, security_operator
export function canRevokeTenantSupport(platformRole) {
  return ["platform_administrator", "security_operator"].includes(platformRole);
}

// tenant_support.break_glass: SECURITY_OPERATOR only (in EXPLICIT_ONLY_CAPABILITIES)
export function canBreakGlass(platformRole) {
  return platformRole === "security_operator";
}

// tenant_support.review_break_glass: platform_administrator, security_operator, auditor
export function canReviewBreakGlass(platformRole) {
  return ["platform_administrator", "security_operator", "auditor"].includes(platformRole);
}

