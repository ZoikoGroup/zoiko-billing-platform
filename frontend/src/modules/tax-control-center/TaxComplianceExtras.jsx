import { Navigate } from "react-router-dom";
import { Lock } from "lucide-react";

import { getStoredUser } from "../../api/client";
import { PageHeader } from "../../components/billing-ui";
import { MUTED, PANEL, STRONG } from "./shared";
import { canReadCertification, canReadComplianceDashboard, canReadTenantApprovals } from "./access";
import TenantApprovalsScreen from "./TenantApprovalsScreen";
import ComplianceDashboardScreen from "./ComplianceDashboardScreen";
import CertificationScreen from "./CertificationScreen";

import { platformRolesOf } from "../../config/roles";
/* Tax & Compliance pages (D6) outside the Tax Control Center console: Tenant
 * Approvals, Compliance Dashboard, Certification & Release. Each is guarded by
 * its own role set (mirroring the backend capability) and shows a no-access
 * page otherwise. */

function NoAccess({ title, roles }) {
  return (
    <div className={`${PANEL} mx-auto max-w-xl text-center`} role="alert">
      <Lock className="mx-auto mb-3 h-8 w-8 text-slate-500" aria-hidden="true" />
      <h1 className={`text-lg font-bold ${STRONG}`}>No access to {title}</h1>
      <p className={`mt-2 text-sm ${MUTED}`}>
        This page is for {roles}. Platform Administrator does not include it by default; ask a platform administrator to
        assign the role if you need it.
      </p>
    </div>
  );
}

function Shell({ title, description, children }) {
  return (
    <div className="space-y-5">
      <PageHeader title={title} description={description}
                  crumbs={[{ label: "Super Admin", href: "/super-admin/dashboard" }, { label: "Tax & Compliance" }, { label: title }]} />
      {children}
    </div>
  );
}

export function TenantApprovalsPage() {
  const user = getStoredUser();
  if (!user) return <Navigate to="/login" replace />;
  if (!canReadTenantApprovals(platformRolesOf(user))) return <NoAccess title="Tenant Approvals" roles="the Tenant Tax Approver" />;
  return <Shell title="Tenant Approvals" description="Approve or reject organizations' tax activations and regime changes from a redacted view."><TenantApprovalsScreen /></Shell>;
}

export function ComplianceDashboardPage() {
  const user = getStoredUser();
  if (!user) return <Navigate to="/login" replace />;
  if (!canReadComplianceDashboard(platformRolesOf(user))) return <NoAccess title="the Compliance Dashboard" roles="the Tenant Tax Approver, Tax Publisher and Auditor" />;
  return <Shell title="Compliance Dashboard" description="Counts per organization. No identifiers, names or amounts."><ComplianceDashboardScreen /></Shell>;
}

export function CertificationPage() {
  const user = getStoredUser();
  if (!user) return <Navigate to="/login" replace />;
  if (!canReadCertification(platformRolesOf(user))) return <NoAccess title="Certification & Release" roles="release signatories, the Tax Publisher and the Auditor" />;
  return <Shell title="Certification & Release" description="Release scopes, the eight gates, capability flags and GO / NO-GO."><CertificationScreen user={user} /></Shell>;
}
