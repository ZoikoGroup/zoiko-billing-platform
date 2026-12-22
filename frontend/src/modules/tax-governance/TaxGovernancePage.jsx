import {
  History, Lock,
} from "lucide-react";
import { NavLink, Navigate, useLocation, useParams } from "react-router-dom";
import {
  AlertOctagon, AlertTriangle, BadgeCheck, BarChart3, Building2, ClipboardList, Copy, FileCheck2, Globe2, KeyRound, LayoutDashboard, Package,
  Percent, PlugZap, Scale, ScrollText, ShieldCheck, UserCheck, UserSquare2, Wrench,
} from "lucide-react";

import { getStoredUser } from "../../api/client";
import { PageHeader } from "../../components/billing-ui";
import { MUTED, PANEL, STRONG } from "../tax-control-center/shared";
import { canReadTenantTax, useLegalEntities } from "./common";
import { regimeIs } from "./regime";
import { EntitiesScreen, OverviewScreen, RegimeScreen } from "./EntityScreens";
import { ActivationsScreen, ObligationsScreen } from "./ObligationScreens";
import ApprovalsQueueScreen from "./ApprovalsQueueScreen";
import { ClassificationScreen, CustomerEvidenceScreen, ReviewItemsScreen } from "./EvidenceScreens";
import { ProviderConnectionsScreen, ProviderTransactionsScreen } from "./ProviderScreens";
import { ReportsScreen, canReadTaxReports } from "./ReportsScreen";
import { IndiaEvidenceScreen } from "./IndiaEvidenceScreen";
import { FailedCalculationsScreen, LiabilityScreen, RuleHistoryScreen } from "./LiabilityScreens";
import { ReferenceRatesScreen } from "./ReferenceRatesScreen";
import { MfaScreen } from "./MfaScreen";
import { ShadowScreen } from "./ShadowScreen";
import { RemediationScreen } from "./RemediationScreen";
import { RetroScreen } from "./RetroScreen";

/* Tenant Settings → Taxes (ZB-TAX-ARCH-001 Phase 5b): T1–T8. Tenant data
 * only, through the tenant tax API. The existing Tax Rates and Tax
 * Configuration pages are untouched: a legacy-manual tenant keeps working
 * exactly as before until a regime switch is approved. */

// Navigation only: the four groups below arrange the same sections and keep every route (/billing/tax/governance/<key>).
// "Advanced" holds the technical screens, collapsed by default. governedOnly sections are listed only once an entity is governed
// (their routes always work). The old "Finance Approver queue" is the Approvals page (/billing/approvals).
export const GOVERNANCE_GROUPS = ["Setup", "Work queues", "Reports", "Approvals", "Advanced"];
export const APPROVALS_PATH = "/billing/approvals";

export const GOVERNANCE_SECTIONS = [
  { key: "overview", group: "Setup", label: "Overview", icon: LayoutDashboard, element: OverviewScreen },
  { key: "entities", group: "Setup", label: "Legal entities", icon: Building2, element: EntitiesScreen },
  { key: "registrations", group: "Setup", label: "Registrations", icon: FileCheck2, element: ObligationsScreen },
  { key: "classification", group: "Setup", label: "Product classification", icon: Package, element: ClassificationScreen },
  { key: "customers", group: "Setup", label: "Customer tax evidence", icon: UserSquare2, element: CustomerEvidenceScreen },
  { key: "providers", group: "Setup", label: "Provider connections", icon: PlugZap, element: ProviderConnectionsScreen, governedOnly: true },
  { key: "rates", group: "Advanced", label: "Reference rates", icon: Percent, element: ReferenceRatesScreen },
  { key: "mfa", group: "Advanced", label: "MFA", icon: KeyRound, element: MfaScreen },
  { key: "review", group: "Work queues", label: "Review items", icon: ClipboardList, element: ReviewItemsScreen },
  { key: "transactions", group: "Advanced", label: "Provider transactions", icon: AlertOctagon, element: ProviderTransactionsScreen, governedOnly: true },
  { key: "failed-calculations", group: "Work queues", label: "Failed calculations", icon: AlertTriangle, element: FailedCalculationsScreen, visibleTo: canReadTaxReports, governedOnly: true },
  { key: "remediation", group: "Advanced", label: "Remediation", icon: Wrench, element: RemediationScreen },
  { key: "reports", group: "Reports", label: "Reports", icon: BarChart3, element: ReportsScreen },
  { key: "liabilities", group: "Reports", label: "Tax liabilities", icon: Scale, element: LiabilityScreen, visibleTo: canReadTaxReports },
  { key: "rule-history", group: "Reports", label: "Rule history", icon: ScrollText, element: RuleHistoryScreen, visibleTo: canReadTaxReports },
  { key: "india-evidence", group: "Reports", label: "India evidence", icon: Globe2, element: IndiaEvidenceScreen, visibleTo: canReadTaxReports },
  { key: "shadow", group: "Advanced", label: "Shadow compare", icon: Copy, element: ShadowScreen },
  { key: "retro", group: "Advanced", label: "Retroactive analysis", icon: History, element: RetroScreen },
  { key: "approvals", group: "Approvals", label: "Approvals", icon: UserCheck, element: ApprovalsQueueScreen, redirectTo: APPROVALS_PATH },
  { key: "activations", group: "Approvals", label: "Activations", icon: BadgeCheck, element: ActivationsScreen },
  { key: "regime", group: "Approvals", label: "Regime", icon: ShieldCheck, element: RegimeScreen },
];

function NoTenantAccess() {
  return (
    <div className={`${PANEL} mx-auto max-w-xl text-center`} role="alert">
      <Lock className="mx-auto mb-3 h-8 w-8 text-slate-500" aria-hidden="true" />
      <h1 className={`text-lg font-bold ${STRONG}`}>No access to tax governance</h1>
      <p className={`mt-2 text-sm ${MUTED}`}>
        These settings are for your organization's admins, billing admins, finance approvers and auditors. Ask an
        organization admin if you need access.
      </p>
    </div>
  );
}

export default function TaxGovernancePage() {
  const user = getStoredUser();
  if (!canReadTenantTax(user?.role)) return <NoTenantAccess />;
  return <GovernanceShell user={user} />;
}

function GovernanceShell({ user }) {
  const { section } = useParams();
  const location = useLocation();
  const { entities } = useLegalEntities();
  const usesGoverned = entities.some((e) => regimeIs(e.tax_regime, "GOVERNED"));
  const visible = GOVERNANCE_SECTIONS.filter((s) => !s.visibleTo || s.visibleTo(user?.role));
  const current = visible.find((s) => s.key === section);
  if (!current) return <Navigate to="/billing/tax/governance/overview" replace state={GOVERNANCE_SECTIONS.some((s) => s.key === section) ? { noAccess: location.pathname } : undefined} />;
  if (current.redirectTo) return <Navigate to={current.redirectTo} replace />;
  const navItems = visible.filter((s) => !s.redirectTo && (!s.governedOnly || usesGoverned || s.key === section));
  const Screen = current.element;
  return (
    <div className="space-y-5">
      <PageHeader
        title="Tax governance"
        description="Entities, registrations, activations and evidence for governed tax. Tax activations are approved by Zoiko. Other proposals are approved by your Finance Approver, or, if you have none, by another Org Admin (or by you after confirming, if you are the only admin)."
        icon={ShieldCheck}
        crumbs={[{ label: "Tax", href: "/billing/tax" }, { label: "Tax governance" }]}
      />
      <nav aria-label="Tax governance sections" className="space-y-2 rounded-2xl border border-slate-200 bg-slate-50/60 p-2 dark:border-slate-700 dark:bg-slate-900">
        {GOVERNANCE_GROUPS.map((group) => {
          const items = navItems.filter((s) => s.group === group);
          if (!items.length) return null;
          const links = items.map(({ key, label, icon: Icon }) => (
            <NavLink
              key={key}
              to={`/billing/tax/governance/${key}`}
              className={({ isActive }) => `inline-flex min-h-11 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border px-3.5 py-2 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 md:min-h-0 ${
                isActive
                  ? "border-slate-200 bg-white text-slate-900 shadow-sm dark:border-slate-600 dark:bg-slate-800 dark:text-white"
                  : "border-transparent text-slate-600 hover:bg-white hover:text-slate-800 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              <Icon size={15} aria-hidden="true" />
              {label}
            </NavLink>
          ));
          if (group === "Advanced") {
            return (
              <details key={group} open={items.some((s) => s.key === section)} data-testid="advanced-tabs">
                <summary className="cursor-pointer px-2 py-1 text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-300">Advanced</summary>
                <div role="group" aria-label={group} className="mt-1 flex flex-wrap items-center gap-1">{links}</div>
              </details>
            );
          }
          return (
            <div key={group} role="group" aria-label={group} className="flex flex-wrap items-center gap-1">
              <span className="w-24 shrink-0 px-2 text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-300">{group}</span>
              {links}
            </div>
          );
        })}
      </nav>
      <Screen user={user} />
    </div>
  );
}
