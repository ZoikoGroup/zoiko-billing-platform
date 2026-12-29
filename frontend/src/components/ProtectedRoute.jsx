import React, { useEffect, useState } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";

import { getAccessToken, getStoredUser } from "../api/client";
import { AUTH_INVALID_EVENT } from "../service/api";
import { ROLE_DEFAULT_REDIRECT, financeApproverMayOpen } from "../config/roles";

const ROLE_PATH_RULES = {
  // Super Admin belongs to no single organization. The Organization Admin
  // surface (/organization-admin/*) assumes exactly one — its endpoints
  // call get_organization_id(), which rejects a super_admin token outright
  // ("Super Admin must use get_super_admin_organization_id() to explicitly
  // select an organization"). /billing/* is org-scoped the same way, just
  // via a different failure path: its endpoints pass through
  // current_user.organization_id (None for super_admin) into
  // BillingDashboardService etc., which hits seed_billing_configuration()
  // and raises "Organization with id 'id' not found" — confirmed by
  // calling get_full_dashboard(organization_id=None) directly against the
  // real DB. Rather than let a super_admin land on a page that's
  // guaranteed to crash, route them to their own equivalent tooling
  // (Super Admin → Tenants → Administrators & Users, Organizations, etc.).
  super_admin: (pathname) =>
    pathname !== "/organization-admin" && !pathname.startsWith("/organization-admin/") &&
    pathname !== "/billing" && !pathname.startsWith("/billing/"),
  org_admin: (pathname) =>
    pathname === "/organization-admin" ||
    pathname.startsWith("/organization-admin/") ||
    pathname === "/billing" ||
    pathname.startsWith("/billing/"),
  billing_admin: (pathname) =>
    pathname === "/billing" ||
    pathname.startsWith("/billing/"),
  // Finance Approver and Auditor are billing-plane roles with no organization
  // or super-admin surface of their own — server-side dependencies
  // (get_current_finance_approver / get_current_auditor_or_above) gate the
  // specific mutations/reads each can perform within /billing/*.
  // Since 15 Dec 2026 the Finance Approver also has accounting export and payout reconciliation.
  // The billing screens a Finance Approver may open are the read-only ones (financeApproverMayOpen); the rest go to the
  // no-access notice, as for any role.
  finance_approver: (pathname) =>
    financeApproverMayOpen(pathname) ||
    pathname === "/organization-admin/accounting-export" ||
    pathname === "/organization-admin/payout-reconciliation",
  auditor: (pathname) =>
    pathname === "/billing" ||
    pathname.startsWith("/billing/"),
};

export default function ProtectedRoute() {
  const location = useLocation();
  // The session can end while a page is open. Go to sign-in then (and back here after it), instead of leaving the person on a
  // page that only says "sign in again" (item 129).
  const [ended, setEnded] = useState(false);
  useEffect(() => {
    const onEnd = () => setEnded(true);
    window.addEventListener(AUTH_INVALID_EVENT, onEnd);
    return () => window.removeEventListener(AUTH_INVALID_EVENT, onEnd);
  }, []);
  if (!getAccessToken()) {
    // Zoiko staff pages have their own sign-in (22 Dec 2026).
    const staffArea = location.pathname.startsWith("/super-admin");
    return <Navigate to={staffArea ? "/super-admin/login" : "/login"} replace state={{ from: location, ...(ended ? { sessionEnded: true } : {}) }} />;
  }
  const user = getStoredUser();
  const role = user?.role;
  // Invited Zoiko staff stay unverified until they set up MFA; until then only the setup page works (the server enforces it too).
  if (role === "super_admin" && user?.mfa_enrolment_required === true && location.pathname !== "/auth/mfa-required") {
    return <Navigate to="/auth/mfa-required" replace />;
  }
  if (role && ROLE_PATH_RULES[role]) {
    const isAllowed = ROLE_PATH_RULES[role](location.pathname);
    if (!isAllowed) {
      return <Navigate to={ROLE_DEFAULT_REDIRECT[role] || "/login"} replace state={{ noAccess: location.pathname }} />;
    }
  }
  return <Outlet />;
}
