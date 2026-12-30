import { Navigate, useSearchParams } from "react-router-dom";

import { getStoredUser } from "../../api/client";
import { PageHeader } from "../../components/billing-ui";
import RoleAccessNotice from "../../components/RoleAccessNotice";
import { CERTIFICATION_READERS, COMPLIANCE_READERS, TENANT_APPROVAL_READERS, canReadCertification, canReadComplianceDashboard, canReadTenantApprovals } from "./access";
import TenantApprovalsScreen from "./TenantApprovalsScreen";
import ComplianceDashboardScreen from "./ComplianceDashboardScreen";
import CertificationScreen from "./CertificationScreen";

import { platformRolesOf } from "../../config/roles";
/* Tax & Compliance pages (D6) outside the Tax Control Center console: Tenant
 * Approvals, Compliance Dashboard, Certification & Release. Each is guarded by
 * its own role set (mirroring the backend capability) and shows a no-access
 * page otherwise. */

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
  const [params] = useSearchParams();
  if (!user) return <Navigate to="/login" replace />;
  if (!canReadTenantApprovals(platformRolesOf(user))) return <RoleAccessNotice title="Tenant Approvals" roles={TENANT_APPROVAL_READERS} />;
  return <Shell title="Tenant Approvals" description="Approve or reject organizations' tax activations and regime changes from a redacted view."><TenantApprovalsScreen focus={{ bundle: params.get("bundle"), item: params.get("item"), policy: params.get("policy") }} /></Shell>;
}

export function ComplianceDashboardPage() {
  const user = getStoredUser();
  if (!user) return <Navigate to="/login" replace />;
  if (!canReadComplianceDashboard(platformRolesOf(user))) return <RoleAccessNotice title="the Compliance Dashboard" roles={COMPLIANCE_READERS} />;
  return <Shell title="Compliance Dashboard" description="Counts per organization. No identifiers, names or amounts."><ComplianceDashboardScreen /></Shell>;
}

export function CertificationPage() {
  const user = getStoredUser();
  if (!user) return <Navigate to="/login" replace />;
  if (!canReadCertification(platformRolesOf(user))) return <RoleAccessNotice title="Certification & Release" roles={CERTIFICATION_READERS} />;
  return <Shell title="Certification & Release" description="Release scopes, the eight gates, capability flags and GO / NO-GO."><CertificationScreen user={user} /></Shell>;
}
