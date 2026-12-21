// Tax Control Center access (Phase 5a). Client-side MIRROR of the backend's
// tax_registry.* capabilities (app/core/capabilities.py): they are
// EXPLICIT_ONLY, so platform_administrator gets no access by default. Used
// to guard routes and hide actions; the backend remains the authority.
import { hasAnyPlatformRole, platformRolesOf } from "../../config/roles";

export const TAX_REVIEWER = "tax_reviewer";
export const TAX_PUBLISHER = "tax_publisher";

export function canReadTaxRegistry(platformRole) {
  return hasAnyPlatformRole(platformRole, [TAX_REVIEWER, TAX_PUBLISHER]);
}

/** Draft, amend, validate, submit (the maker). */
export function canWriteTaxRegistry(platformRole) {
  return hasAnyPlatformRole(platformRole, [TAX_REVIEWER]);
}

/** Approve, reject, publish (the checker). */
export function canApproveTaxRegistry(platformRole) {
  return hasAnyPlatformRole(platformRole, [TAX_PUBLISHER]);
}

export const MAKER_REASON = "You prepared or submitted this change; a different person must approve it.";
export const ROLE_REASON = "Your role cannot approve tax registry changes (TAX_PUBLISHER only).";

/**
 * Why the current user can't approve or publish a version, or null. Mirrors
 * the inbox's reason_if_not for screens that show a version directly.
 */
export function approveBlockedReason(user, version) {
  if (!canApproveTaxRegistry(platformRolesOf(user))) return ROLE_REASON;
  const me = user?.id;
  const authors = [version?.maker_user_id, version?.created_by_user_id, version?.adopted_by_user_id];
  if (me != null && authors.some((id) => id != null && id === me)) return MAKER_REASON;
  return null;
}

// ── Tax & Compliance (D6, P0-9, P0-10): client-side MIRRORS of the backend's
// tenant_tax.*, tax_compliance.read and tax_certification.* capabilities (all
// explicit-only: platform_administrator gets none of them). The backend is
// the authority; these only decide what to show.
export const TENANT_TAX_APPROVER = "tenant_tax_approver";
export const RELEASE_SIGNATORY = "release_signatory";
export const AUDITOR = "auditor";

export function canReadTenantApprovals(platformRole) {
  return hasAnyPlatformRole(platformRole, [TENANT_TAX_APPROVER]);
}

export function canReadComplianceDashboard(platformRole) {
  return hasAnyPlatformRole(platformRole, [TENANT_TAX_APPROVER, TAX_PUBLISHER, AUDITOR]);
}

export function canReadCertification(platformRole) {
  return hasAnyPlatformRole(platformRole, [RELEASE_SIGNATORY, TAX_PUBLISHER, AUDITOR]);
}

/** Change a flag's enforcement mode (tax_certification.mode): the platform administrator only (D-R2-c). */
export function canChangeCertificationModes(platformRole) {
  return hasAnyPlatformRole(platformRole, ["platform_administrator"]);
}

/** Register scopes, move state, sign gates, switch flags (tax_certification.manage / .sign). */
export function canManageCertification(platformRole) {
  return hasAnyPlatformRole(platformRole, [RELEASE_SIGNATORY]);
}
