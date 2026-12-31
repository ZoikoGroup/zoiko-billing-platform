import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertCircle, Plus, RefreshCw, TrendingUp, Users, Wallet } from "lucide-react";

import { StatCard } from "../../components/saas-ui";
import { useAuth } from "../../context/AuthContext";
import { getOrganizationDashboardStats } from "../../service/orgAdminService";
import { parseInstant } from "../../utils/billing-helpers";
import { getCurrencyInfo, getCurrencySymbol } from "../../utils/currency";
import { getOrgBaseCurrency, isOrgCurrencyUnavailable, loadGlobalCurrency } from "../billing/utils/CurrencyContext";
import useLatestRequest from "../billing/utils/useLatestRequest";
import ReadyToInvoice from "../tax-governance/ReadyToInvoice";
import DashboardInsights from "./DashboardInsights";
import NeedsAttention from "./NeedsAttention";
import RecentCustomersTable from "./RecentCustomersTable";

/* Home of an Org Admin (item 347): a calm "Today". Who and when, four figures, one list of what needs them, then the detail. */

const todayLabel = () => new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" });

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

export function timeLabel(value) {
  const date = parseInstant(value);
  return date ? date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "";
}

function moneyIn(currency) {
  return (amount) => {
    if (amount == null || Number.isNaN(Number(amount))) return "—";
    if (!currency) return isOrgCurrencyUnavailable() ? "Currency not configured" : "—";
    const digits = getCurrencyInfo(currency)?.decimalDigits ?? 2;
    return `${getCurrencySymbol(currency)}${Number(amount).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
  };
}

const some = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

export default function OrgAdminDashboardPage() {
  const { user, role } = useAuth();
  const [stats, setStats] = useState(null);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [updatedAt, setUpdatedAt] = useState(null);
  // Only the latest fetch may change the screen; an answer that comes after leaving is dropped.
  const beginRequest = useLatestRequest();

  const load = useCallback(() => {
    const isCurrent = beginRequest();
    setLoading(true);
    Promise.all([getOrganizationDashboardStats().catch(() => null), loadGlobalCurrency().catch(() => null)]).then(([s]) => {
      if (!isCurrent()) return;
      if (s) { setStats(s); setUpdatedAt(new Date()); }
      setFailed(!s);
      setLoading(false);
    });
  }, [beginRequest]);
  useEffect(() => { load(); }, [load]);

  const name = user?.first_name || user?.name || "there";
  const money = moneyIn(stats?.currency || getOrgBaseCurrency() || "");
  const rules = stats?.customer_count_rules || {};
  const state = { loading: loading && !stats, error: failed && !stats, onRetry: load };
  const total = stats?.total_customers ?? 0;
  const active = stats?.active_customers ?? 0;

  return (
    <div className="saas-page mx-auto max-w-[1200px]">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div className="brand-strip min-w-0 pt-2.5">
          <h1 className="break-words text-2xl font-semibold text-brand-navy dark:text-slate-50">{greeting()}, {name}</h1>
          <p className="mt-0.5 text-sm text-slate-600 dark:text-slate-300">{todayLabel()}{updatedAt ? <span className="hidden sm:inline"> · Updated {timeLabel(updatedAt)}</span> : null}</p>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={load} disabled={loading} aria-label="Refresh dashboard"
            className="inline-flex h-11 w-11 items-center justify-center rounded-lg border border-brand-navy/35 bg-white text-brand-navy hover:border-brand-600 hover:bg-brand-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 disabled:opacity-60 sm:h-10 sm:w-10 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700">
            <RefreshCw size={16} aria-hidden="true" className={loading ? "animate-spin motion-reduce:animate-none" : ""} />
          </button>
          <Link to="/billing/invoices/create"
            className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-brand-600 px-4 text-sm font-semibold text-white hover:bg-brand-700 hover:bg-brand-gradient-strong hover:shadow-md focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 sm:min-h-10">
            <Plus size={16} aria-hidden="true" /> Create invoice
          </Link>
        </div>
      </div>

      <div className="mb-6 grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4" data-testid="org-kpi-grid">
        <StatCard {...state} label="Outstanding" icon={Wallet} testId="kpi-outstanding" to="/billing/invoices" value={money(stats?.outstanding_amount)}
          helper={`Across ${some(stats?.open_invoices ?? 0, "open invoice")}`} />
        <StatCard {...state} label="Revenue this month" icon={TrendingUp} tone="cyan" testId="kpi-revenue" to="/billing/reports" value={money(stats?.revenue_this_month)} helper="Invoices issued this month" />
        <StatCard {...state} label="Overdue" icon={AlertCircle} tone={stats?.overdue_invoices ? "red" : "green"} testId="kpi-overdue" to="/billing/invoices?status=overdue" value={stats?.overdue_invoices ?? 0}
          helper={stats?.overdue_invoices ? `${stats.overdue_invoices === 1 ? "Invoice" : "Invoices"} past the due date` : "Nothing is overdue"} />
        <StatCard {...state} label="Customers" icon={Users} tone="navy" testId="kpi-customers" to="/billing/customers" value={total} helper={`${active} active`}
          help={rules.total ? `Total: ${rules.total} Active: ${rules.active}` : undefined} />
      </div>

      <NeedsAttention role={role} />
      <ReadyToInvoice />
      <DashboardInsights />
      <RecentCustomersTable totalCustomers={total} />
    </div>
  );
}
