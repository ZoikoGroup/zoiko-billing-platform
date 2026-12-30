import { useEffect } from "react";
import { NavLink, Navigate, useParams } from "react-router-dom";
import {
  Activity, BadgeCheck, BookOpenCheck, Coins, Copy, FileSearch, FileStack, Globe2, History, Inbox, Landmark, LayoutDashboard, ListTree, Map, Percent, Radar, ListChecks } from "lucide-react";

import { getStoredUser } from "../../api/client";
import { ScrollRow } from "../../components/scroll-row";
import { useMfaSettings } from "../../service/mfaSettings";
import { PageHeader } from "../../components/billing-ui";
import { canReadTaxRegistry } from "./access";
import { NoAccess } from "./shared";
import CountryChecklistScreen from "./CountryChecklistScreen";
import ApprovalsInboxScreen from "./ApprovalsInboxScreen";
import SourceRegisterScreen from "./SourceRegisterScreen";
import RatesScreen from "./RatesScreen";
import MarketAvailabilityScreen from "./MarketAvailabilityScreen";
import RulePacksScreen from "./RulePacksScreen";
import ProviderOperationsScreen, { FindingsScreen } from "./ProviderOperationsScreen";
import { ExplorerScreen, OverviewScreen } from "./ReadOnlyScreens";
import TaxCodesScreen from "./TaxCodesScreen";
import ShadowSelectionScreen from "./ShadowSelectionScreen";
import RetroAnalysesScreen from "./RetroScreens";
import SourceMonitoringScreen from "./SourceMonitoringScreen";
import FxPolicyScreen from "./FxPolicyScreen";
import SourceLicencesScreen from "./SourceLicencesScreen";
import VerificationServicesScreen from "./VerificationServicesScreen";

import { platformRolesOf } from "../../config/roles";
/* Tax Control Center (ZB-TAX-ARCH-001 Phase 5a): the platform tax-ops
 * console's sign-off screens. Zoiko tax staff only (TAX_REVIEWER,
 * TAX_PUBLISHER); every other platform role, platform administrators
 * included, sees the no-access page. Platform data only. */

export const TAX_SECTIONS = [
  { key: "overview", label: "Overview", icon: LayoutDashboard, element: OverviewScreen },
  { key: "inbox", label: "Approvals inbox", icon: Inbox, element: ApprovalsInboxScreen },
  { key: "launch", label: "Launch a country", icon: ListChecks, element: CountryChecklistScreen },
  { key: "sources", label: "Source register", icon: Landmark, element: SourceRegisterScreen },
  { key: "source-monitoring", label: "Source monitoring", icon: Radar, element: SourceMonitoringScreen },
  { key: "rates", label: "Rates & change review", icon: Percent, element: RatesScreen },
  { key: "availability", label: "Market availability", icon: Map, element: MarketAvailabilityScreen },
  { key: "rule-packs", label: "Rule packs", icon: BookOpenCheck, element: RulePacksScreen },
  { key: "explorer", label: "Jurisdictions & rates", icon: Globe2, element: ExplorerScreen },
  { key: "tax-codes", label: "Tax codes", icon: ListTree, element: TaxCodesScreen },
  { key: "providers", label: "Provider operations", icon: Activity, element: ProviderOperationsScreen },
  // D6 tabs, empty-state stubs until P1-1 / P1-9 / P2-1 fill them.
  { key: "fx-policy", label: "Statutory FX policy", icon: Coins, element: FxPolicyScreen },
  { key: "verification", label: "Verification services", icon: BadgeCheck, element: VerificationServicesScreen },
  { key: "licences", label: "Source licences", icon: FileStack, element: SourceLicencesScreen },
  { key: "findings", label: "Findings", icon: FileSearch, element: FindingsScreen },
  { key: "shadow", label: "Shadow compare", icon: Copy, element: ShadowSelectionScreen },
  { key: "retro", label: "Retroactive analyses", icon: History, element: RetroAnalysesScreen },
];

const TOP_BAR_PX = 81;                                       // the app's fixed top bar (65px) and a little air

export default function TaxControlCenterPage() {
  // Item 143: whatever is scrolled to or focused stops below the fixed top bar, not behind it.
  useEffect(() => {
    const root = document.documentElement;
    const before = root.style.scrollPaddingTop;
    root.style.scrollPaddingTop = `${TOP_BAR_PX}px`;
    return () => { root.style.scrollPaddingTop = before; };
  }, []);
  const { section } = useParams();
  const { staffRequired } = useMfaSettings();      // SUPER_ADMIN_MFA_REQUIRED: the words about MFA follow the server setting
  const user = getStoredUser();
  if (!canReadTaxRegistry(platformRolesOf(user))) return <NoAccess />;
  const current = TAX_SECTIONS.find((s) => s.key === section);
  if (!current) return <Navigate to="/super-admin/tax/inbox" replace />;
  const Screen = current.element;
  return (
    <div className="space-y-5">
      <PageHeader
        title="Tax Control Center"
        description={`Sign-off console for the platform tax registry: sources, rates, market availability and rule packs. Every change needs a maker and a different checker${staffRequired ? "; approving and publishing need MFA" : ""}.`}
        icon={FileStack}
        crumbs={[{ label: "Super Admin", href: "/super-admin/dashboard" }, { label: "Tax Control Center" }]}
      />
      <ScrollRow activeKey={current.key} arrows>
      <nav aria-label="Tax Control Center sections" className="flex w-max min-w-full gap-1 rounded-2xl border border-slate-200 bg-slate-50/60 p-1 dark:border-slate-700 dark:bg-slate-900">
        {TAX_SECTIONS.map(({ key, label, icon: Icon }) => (
          <NavLink
            key={key}
            to={`/super-admin/tax/${key}`}
            className={({ isActive }) => `inline-flex min-h-11 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border px-3.5 py-2 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 md:min-h-0 ${
              isActive
                ? "border-slate-200 bg-white text-slate-900 shadow-sm dark:border-slate-600 dark:bg-slate-800 dark:text-white"
                : "border-transparent text-slate-600 hover:bg-white hover:text-slate-800 dark:text-slate-300 dark:hover:bg-slate-800"
            }`}
          >
            <Icon size={15} aria-hidden="true" />
            {label}
          </NavLink>
        ))}
      </nav>
      </ScrollRow>
      <Screen user={user} />
    </div>
  );
}
