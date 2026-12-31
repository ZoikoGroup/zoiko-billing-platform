import {
  History, Lock,
} from "lucide-react";
import { useState } from "react";
import { Link, NavLink, Navigate, useLocation, useParams } from "react-router-dom";
import {
  AlertOctagon, AlertTriangle, BadgeCheck, BarChart3, Building2, ClipboardList, Copy, FileCheck2, Globe2, KeyRound, LayoutDashboard, Package,
  Percent, Plus, PlugZap, Scale, ScrollText, ShieldCheck, UserCheck, UserSquare2, Wrench,
} from "lucide-react";

import { getStoredUser } from "../../api/client";
import { ScrollRow } from "../../components/scroll-row";
import { ROLE_LABELS } from "../../config/roles";
import { MUTED, PANEL, STRONG } from "../tax-control-center/shared";
import { canPropose, canReadTenantTax, useLegalEntities } from "./common";
import { HowTaxWorks, HowTaxWorksButton } from "./OverviewParts";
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
import MfaOffMessage from "./MfaOffMessage";
import { useMfaSettings } from "../../service/mfaSettings";
import { ShadowScreen } from "./ShadowScreen";
import { RemediationScreen } from "./RemediationScreen";
import { RetroScreen } from "./RetroScreen";
import { CountrySetupScreen } from "./CountrySetupScreen";

/* Tenant Settings → Taxes (ZB-TAX-ARCH-001 Phase 5b): T1–T8. Tenant data
 * only, through the tenant tax API. The existing Tax Rates and Tax
 * Configuration pages are untouched: a legacy-manual tenant keeps working
 * exactly as before until a regime switch is approved. */

// Navigation only: the five groups below arrange the same sections and keep every route (/billing/tax/governance/<key>).
// One underline tab per group; the pages of the current group show as a secondary list. "Advanced" holds the technical screens. governedOnly sections are listed only once an entity is governed
// (their routes always work). The old "Finance Approver queue" is the Approvals page (/billing/approvals).
export const GOVERNANCE_GROUPS = ["Overview", "Setup", "Activity", "Reports", "Advanced"];
export const APPROVALS_PATH = "/billing/approvals";

export const GOVERNANCE_SECTIONS = [
  { key: "overview", group: "Overview", label: "Overview", icon: LayoutDashboard, element: OverviewScreen },
  { key: "country-setup", group: "Setup", label: "Set up a country", icon: Globe2, element: CountrySetupScreen },
  { key: "entities", group: "Setup", label: "Legal entities", icon: Building2, element: EntitiesScreen },
  { key: "registrations", group: "Setup", label: "Registrations", icon: FileCheck2, element: ObligationsScreen },
  { key: "classification", group: "Setup", label: "Product classification", icon: Package, element: ClassificationScreen },
  { key: "customers", group: "Setup", label: "Customer tax evidence", icon: UserSquare2, element: CustomerEvidenceScreen },
  { key: "providers", group: "Setup", label: "Provider connections", icon: PlugZap, element: ProviderConnectionsScreen, governedOnly: true },
  { key: "rates", group: "Setup", label: "Reference rates", icon: Percent, element: ReferenceRatesScreen },
  { key: "mfa", group: "Setup", label: "MFA", icon: KeyRound, element: MfaScreen },
  { key: "review", group: "Activity", label: "Review items", icon: ClipboardList, element: ReviewItemsScreen },
  { key: "transactions", group: "Activity", label: "Provider transactions", icon: AlertOctagon, element: ProviderTransactionsScreen, governedOnly: true },
  { key: "failed-calculations", group: "Activity", label: "Failed calculations", icon: AlertTriangle, element: FailedCalculationsScreen, visibleTo: canReadTaxReports, governedOnly: true },
  { key: "remediation", group: "Activity", label: "Remediation", icon: Wrench, element: RemediationScreen },
  { key: "reports", group: "Reports", label: "Reports", icon: BarChart3, element: ReportsScreen },
  { key: "liabilities", group: "Reports", label: "Tax liabilities", icon: Scale, element: LiabilityScreen, visibleTo: canReadTaxReports },
  { key: "rule-history", group: "Reports", label: "Rule history", icon: ScrollText, element: RuleHistoryScreen, visibleTo: canReadTaxReports },
  { key: "india-evidence", group: "Reports", label: "India evidence", icon: Globe2, element: IndiaEvidenceScreen, visibleTo: canReadTaxReports },
  { key: "shadow", group: "Advanced", label: "Shadow compare", icon: Copy, element: ShadowScreen },
  { key: "retro", group: "Advanced", label: "Retroactive analysis", icon: History, element: RetroScreen },
  { key: "approvals", group: "Activity", label: "Approvals", icon: UserCheck, element: ApprovalsQueueScreen, redirectTo: APPROVALS_PATH },
  { key: "activations", group: "Activity", label: "Activations", icon: BadgeCheck, element: ActivationsScreen },
  { key: "regime", group: "Advanced", label: "Regime", icon: ShieldCheck, element: RegimeScreen },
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
  const [howOpen, setHowOpen] = useState(false);
  const { tenantEnabled } = useMfaSettings();                     // TENANT_MFA_ENABLED=false hides the MFA item from the navigation
  const usesGoverned = entities.some((e) => regimeIs(e.tax_regime, "GOVERNED"));
  const visible = GOVERNANCE_SECTIONS.filter((s) => !s.visibleTo || s.visibleTo(user?.role));
  const current = visible.find((s) => s.key === section);
  if (!current) return <Navigate to="/billing/tax/governance/overview" replace state={GOVERNANCE_SECTIONS.some((s) => s.key === section) ? { noAccess: location.pathname } : undefined} />;
  if (current.redirectTo) return <Navigate to={current.redirectTo} replace />;
  const navItems = visible.filter((s) => !s.redirectTo && (!s.governedOnly || usesGoverned || s.key === section) && !(s.key === "mfa" && !tenantEnabled));
  const Screen = current.key === "mfa" && !tenantEnabled ? MfaOffMessage : current.element;
  const tabs = GOVERNANCE_GROUPS.map((group) => ({ group, items: navItems.filter((s) => s.group === group) })).filter((t) => t.items.length);
  const currentGroup = current.group;
  const subItems = (tabs.find((t) => t.group === currentGroup)?.items) || [];
  const onOverview = current.key === "overview";
  const role = ROLE_LABELS[user?.role];
  const context = [user?.organization_name, role].filter(Boolean).join(" · ");
  // Item 374: the overview is one of the dashboards that follow dark mode.
  return (
    <div className={`space-y-6 ${section === "overview" ? "saas-page" : ""}`}>
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          {context ? <p className="text-[13px] font-medium text-slate-600 dark:text-slate-300" data-testid="tax-context">{context}</p> : null}
          <h1 className="text-[28px] font-semibold leading-tight text-slate-900 dark:text-slate-50">{onOverview ? "Tax overview" : "Tax governance"}</h1>
          <p className="mt-1 text-[15px] text-slate-600 dark:text-slate-300">
            {onOverview ? "See how tax works for each of your companies, and what to do next." : `${current.label}. Part of tax governance: setup, activity, reports and advanced tools.`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <HowTaxWorksButton onOpen={() => setHowOpen(true)} />
          {onOverview ? (
            <Link to="/billing/tax/governance/country-setup" data-testid="overview-country-setup" className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-blue-700 px-4 text-sm font-semibold text-blue-800 hover:bg-blue-50 focus:outline-none focus-visible:ring-4 focus-visible:ring-blue-200 dark:text-blue-300">
              <Globe2 size={15} aria-hidden="true" /> {canPropose(user?.role) ? "Set up a country" : "See country setup"}
            </Link>
          ) : null}
          {onOverview && canPropose(user?.role) ? (
            <Link to="/billing/tax/governance/entities" className="inline-flex min-h-11 items-center gap-1.5 rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800 focus:outline-none focus-visible:ring-4 focus-visible:ring-blue-200">
              <Plus size={15} aria-hidden="true" /> Add a company
            </Link>
          ) : null}
        </div>
      </header>
      <HowTaxWorks open={howOpen} onClose={() => setHowOpen(false)} />

      <nav aria-label="Tax governance sections" className="border-b border-slate-200 dark:border-slate-700">
        <ScrollRow activeKey={current.group}>
        <ul className="flex min-w-max items-end gap-1">
          {tabs.map(({ group, items }) => {
            const active = group === currentGroup;
            return (
              <li key={group}>
                <Link to={`/billing/tax/governance/${active ? current.key : items[0].key}`} aria-current={active ? "page" : undefined}
                  className={`inline-flex min-h-11 items-center border-b-2 px-4 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 ${
                    active ? "border-blue-700 text-blue-800 dark:border-blue-400 dark:text-blue-300" : "border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900 dark:text-slate-300"}`}>
                  {group}
                </Link>
              </li>
            );
          })}
        </ul>
        </ScrollRow>
      </nav>

      {subItems.length > 1 ? (
        // Item 252: the room this page really has decides, not the window (the Next step panel can take a third of it):
        // a fixed 220px column beside the content, or tabs above it when both don't fit.
        <div className="@container">
        <div className="grid grid-cols-1 gap-6 @2xl:grid-cols-[220px_minmax(0,1fr)]">
          <nav aria-label={`${currentGroup} pages`} data-testid="group-subnav" className="min-w-0">
            <ScrollRow activeKey={current.key} scrollerClassName="overflow-x-auto @2xl:overflow-visible">
            <ul className="flex gap-1 @2xl:flex-col">
              {subItems.map(({ key, label, icon: Icon }) => (
                <li key={key} className="shrink-0 @2xl:shrink">
                  <NavLink to={`/billing/tax/governance/${key}`}
                    className={({ isActive }) => `flex min-h-11 items-center gap-2 whitespace-nowrap rounded-lg @2xl:whitespace-normal px-3 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 ${
                      isActive ? "bg-blue-50 text-blue-800 dark:bg-slate-800 dark:text-blue-300" : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"}`}>
                    <Icon size={15} className="shrink-0" aria-hidden="true" />{label}
                  </NavLink>
                </li>
              ))}
            </ul>
            </ScrollRow>
          </nav>
          <div className="min-w-0"><Screen user={user} onHowItWorks={() => setHowOpen(true)} /></div>
        </div>
        </div>
      ) : <Screen user={user} onHowItWorks={() => setHowOpen(true)} />}
    </div>
  );
}
