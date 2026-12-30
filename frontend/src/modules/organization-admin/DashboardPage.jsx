import React, { useState, useEffect, useMemo, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { getOrganizationDashboardStats, getOrganizationDetails } from "../../service/orgAdminService";
import { getCurrencySymbol, getCurrencyInfo } from "../../utils/currency";
import { loadGlobalCurrency, getOrgBaseCurrency, isOrgCurrencyUnavailable } from "../billing/utils/CurrencyContext";
import useLatestRequest from "../billing/utils/useLatestRequest";
import DashboardInsights from "./DashboardInsights";
import ReadyToInvoice from "../tax-governance/ReadyToInvoice";
import RecentCustomersTable from "./RecentCustomersTable";
import { KPI_TONES, KpiCard, KpiCardSkeleton } from "./KpiCard";
import { parseInstant } from "../../utils/billing-helpers";
import {
  Users,
  FileText,
  AlertTriangle,
  Wallet,
  TrendingUp,
  Repeat,
  Plus,
  RefreshCw,
  Shield,
  FilePlus2,
  CreditCard,
  BarChart3,
} from "lucide-react";

const INK = "#0F172A";
const INK_SOFT = "#475569";
const INK_FAINT = "#5B6B80";
const PRIMARY = "#2563EB";
const PRIMARY_DEEP = "#1D4ED8";
const PRIMARY_LIGHT = "#93C5FD";
const PRIMARY_100 = "#DBEAFE";
const DANGER = "#DC2626";
const DANGER_100 = "#FEF2F2";
const LINE = "#E2E8F0";

function todayLabel() {
  const d = new Date();
  const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const dayNames = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  return `${dayNames[d.getDay()]}, ${d.getDate()} ${monthNames[d.getMonth()]} ${d.getFullYear()}`;
}

function greeting() {
  const h = new Date().getHours();
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
}

export function timeLabel(value) {
  const date = parseInstant(value);
  if (!date) return "";
  return date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

function ErrorState({ message, onRetry }) {
  return (
    <div role="alert" className="mb-5 flex items-start gap-3 rounded-2xl border p-4" style={{ background: DANGER_100, borderColor: "#FECACA" }}>
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white">
        <AlertTriangle className="h-4.5 w-4.5" style={{ color: DANGER }} />
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold" style={{ color: DANGER }}>{message || "Something went wrong"}</p>
        <p className="mt-0.5 text-xs" style={{ color: INK_SOFT }}>Please try again or contact support if the issue persists.</p>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold text-white transition hover:brightness-110"
          style={{ background: DANGER }}
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Retry
        </button>
      )}
    </div>
  );
}

function SectionHeading({ title, subtitle, right }) {
  return (
    <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
      <div>
        <h2 className="text-[15px] font-bold tracking-tight" style={{ color: INK }}>{title}</h2>
        {subtitle && <p className="mt-0.5 text-[12px]" style={{ color: INK_FAINT }}>{subtitle}</p>}
      </div>
      {right}
    </div>
  );
}

const QUICK_ACTIONS = [
  { label: "Add Customer", icon: Plus, path: "/billing/customers", primary: true },
  { label: "Create Invoice", icon: FilePlus2, path: "/billing/invoices/create" },
  { label: "Payments", icon: CreditCard, path: "/billing/payments" },
  { label: "Reports", icon: BarChart3, path: "/billing/reports" },
];

export default function OrgAdminDashboardPage() {
  const { user } = useAuth();
  const navigate = useNavigate();

  const [stats, setStats] = useState(null);
  const [org, setOrg] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [orgCurrency, setOrgCurrency] = useState("");
  const [updatedAt, setUpdatedAt] = useState(null);

  // Only the latest fetch (mount or Retry) may update state; responses that
  // land after unmount are dropped too.
  const beginRequest = useLatestRequest();

  const fetchData = useCallback(() => {
    const isCurrent = beginRequest();
    setLoading(true);
    setError(null);
    Promise.all([
      getOrganizationDashboardStats().catch(() => null),
      getOrganizationDetails().catch(() => null),
      // Ensure the org base currency is loaded (same source as the main
      // Billing Dashboard) so fmtCurrency renders in the correct symbol.
      loadGlobalCurrency().catch(() => null),
    ])
      .then(([s, o]) => {
        if (!isCurrent()) return;
        if (s) setStats(s);
        if (o) setOrg(o);
        setOrgCurrency(s?.currency || getOrgBaseCurrency() || "");
        setUpdatedAt(new Date());
      })
      .catch((err) => { if (isCurrent()) setError(err?.message); })
      .finally(() => { if (isCurrent()) setLoading(false); });
  }, [beginRequest]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  // Trial / suspension state is shown by the app-wide TrialBanner (BillingShell),
  // which is permanent on this dashboard — no second strip here.

  const displayName = user?.first_name || user?.name || "there";
  const orgName = org?.name || user?.organization_name || "Your Organization";
  const orgCode = org?.code || user?.organization_code || "—";
  const orgInitial = (orgName || "?").trim().charAt(0).toUpperCase();

  const totalCustomers = stats?.total_customers ?? 0;
  const activeCustomers = stats?.active_customers ?? 0;
  const activeRate = totalCustomers > 0
    ? Math.round((activeCustomers / totalCustomers) * 100)
    : null;                 // no customers: "—", never a perfect 100%

  const effectiveCurrency = stats?.currency || orgCurrency;

  const formatMoney = useCallback((amount) => {
    if (amount == null) return "—";
    if (!effectiveCurrency && isOrgCurrencyUnavailable()) return "Currency not configured";
    if (!effectiveCurrency) return "—";
    const num = Number(amount);
    if (Number.isNaN(num)) return "—";
    const info = getCurrencyInfo(effectiveCurrency);
    const symbol = getCurrencySymbol(effectiveCurrency);
    const precision = typeof info?.decimalDigits === "number" ? info.decimalDigits : 2;
    return `${symbol}${num.toLocaleString("en-US", { minimumFractionDigits: precision, maximumFractionDigits: precision })}`;
  }, [effectiveCurrency]);

  const kpis = useMemo(() => {
    const openInv = stats?.open_invoices ?? 0;
    const overdue = stats?.overdue_invoices ?? 0;
    const activeSubs = stats?.active_subscriptions ?? 0;
    const orgAdmins = stats?.org_admins ?? 0;
    return [
      {
        key: "outstanding_amount",
        label: "Outstanding Amount",
        icon: Wallet,
        tone: KPI_TONES.rose,
        path: "/billing/invoices",
        value: formatMoney(stats?.outstanding_amount),
        supporting: `Across ${openInv} open invoice${openInv !== 1 ? "s" : ""}`,
        badge: overdue > 0 ? { text: "Action needed", alert: true } : null,
      },
      {
        key: "revenue_this_month",
        label: "Revenue This Month",
        icon: TrendingUp,
        tone: KPI_TONES.emerald,
        path: "/billing/reports",
        value: formatMoney(stats?.revenue_this_month),
        supporting: `${activeSubs} active subscription${activeSubs !== 1 ? "s" : ""}`,
      },
      {
        key: "total_customers",
        label: "Customers",
        icon: Users,
        tone: KPI_TONES.blue,
        path: "/billing/customers",
        value: totalCustomers,
        supporting: `${activeCustomers} active`,
        progress: activeRate,
        progressLabel: "Active customer rate",
      },
      {
        key: "active_subscriptions",
        label: "Active Subscriptions",
        icon: Repeat,
        tone: KPI_TONES.violet,
        path: "/billing/subscriptions",
        value: activeSubs,
        supporting: "Recurring plans currently billing",
      },
      {
        key: "open_invoices",
        label: "Open Invoices",
        icon: FileText,
        tone: KPI_TONES.amber,
        path: "/billing/invoices",
        value: openInv,
        supporting: overdue > 0 ? `${overdue} overdue` : "None overdue",
        progress: openInv > 0 ? Math.round(((openInv - overdue) / openInv) * 100) : null,
        progressLabel: "Not yet overdue",
      },
      {
        key: "billing_admins",
        label: "Billing Admins",
        icon: Shield,
        tone: KPI_TONES.cyan,
        path: "/organization-admin/users",
        value: stats?.billing_admins ?? 0,
        // The tile counts active users with the Billing Admin role; Organization
        // Admins also manage billing but are not Billing Admins, so say so.
        supporting: orgAdmins > 0 ? `${orgAdmins} organization admin${orgAdmins !== 1 ? "s" : ""} also manage billing` : "Team members with billing access",
      },
    ];
  }, [stats, formatMoney, totalCustomers, activeCustomers, activeRate]);

  const ringCirc = 2 * Math.PI * 37;
  const ringFill = (ringCirc * (activeRate ?? 0)) / 100;

  return (
    <div className="mx-auto max-w-[1440px] font-['Inter',system-ui,sans-serif]" style={{ color: INK }}>
      {error && <ErrorState message={error} onRetry={fetchData} />}

      {/* Organization identity + page actions */}
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <div
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-[17px] font-extrabold text-white shadow-sm"
            style={{ background: `linear-gradient(135deg, ${PRIMARY}, #7C3AED)` }}
            aria-hidden="true"
          >
            {orgInitial}
          </div>
          <div className="min-w-0">
            <p className="truncate text-lg font-extrabold leading-tight" style={{ color: INK, letterSpacing: "-0.01em" }}>{orgName}</p>
            <p className="mt-0.5 font-['JetBrains_Mono',monospace] text-[11px] font-medium uppercase tracking-wider" style={{ color: INK_FAINT }}>
              Organization ID &middot; {orgCode}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {updatedAt && (
            <span className="hidden text-[11.5px] sm:inline" style={{ color: INK_FAINT }}>
              Updated {timeLabel(updatedAt)}
            </span>
          )}
          <button
            type="button"
            onClick={fetchData}
            disabled={loading}
            aria-label="Refresh dashboard"
            className="inline-flex items-center gap-1.5 rounded-lg border bg-white px-3 py-2 text-xs font-semibold shadow-sm transition hover:bg-slate-50 disabled:opacity-60"
            style={{ borderColor: LINE, color: INK_SOFT }}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Hero */}
      <div
        className="relative mb-7 overflow-hidden rounded-2xl px-6 py-7 text-white sm:px-8"
        style={{ background: "linear-gradient(135deg, #0B1220 0%, #13213F 55%, #1E1B4B 100%)", boxShadow: "0 20px 40px -24px rgba(37,99,235,0.45)" }}
      >
        <div className="pointer-events-none absolute -right-16 -top-24 h-72 w-72 rounded-full" style={{ background: "radial-gradient(circle, rgba(59,130,246,0.38), transparent 70%)" }} />
        <div className="pointer-events-none absolute -bottom-28 left-1/3 h-64 w-64 rounded-full" style={{ background: "radial-gradient(circle, rgba(139,92,246,0.25), transparent 70%)" }} />
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.07]"
          style={{ backgroundImage: "linear-gradient(rgba(255,255,255,0.6) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.6) 1px, transparent 1px)", backgroundSize: "28px 28px" }}
        />

        <div className="relative z-[1] flex flex-col gap-6 md:flex-row md:items-center md:justify-between">
          <div className="min-w-0">
            <p className="font-['JetBrains_Mono',monospace] text-[11px] font-bold uppercase tracking-[0.12em]" style={{ color: PRIMARY_LIGHT }}>
              {todayLabel()}
            </p>
            <h1 className="mt-2 text-[26px] font-extrabold tracking-tight sm:text-[28px]">{greeting()}, {displayName}</h1>
            <p className="mt-1.5 max-w-[560px] text-[13.5px]" style={{ color: "rgba(255,255,255,0.7)" }}>
              {totalCustomers} customer{totalCustomers !== 1 ? "s" : ""} &middot; {formatMoney(stats?.outstanding_amount)} outstanding across {stats?.open_invoices ?? 0} open invoice{stats?.open_invoices !== 1 ? "s" : ""}.
            </p>
            <div className="mt-5 flex flex-wrap gap-2">
              {QUICK_ACTIONS.map((a) => (
                <button
                  key={a.label}
                  type="button"
                  onClick={() => navigate(a.path)}
                  className="inline-flex items-center gap-2 whitespace-nowrap rounded-full px-4 py-2 text-[13px] font-semibold transition hover:-translate-y-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/60"
                  style={a.primary
                    ? { background: `linear-gradient(135deg, #3B82F6, ${PRIMARY_DEEP})`, color: "#fff", boxShadow: "0 6px 18px rgba(37,99,235,0.4)" }
                    : { background: "rgba(255,255,255,0.08)", color: "#fff", border: "1px solid rgba(255,255,255,0.18)" }}
                >
                  <a.icon className="h-4 w-4" strokeWidth={2.25} />
                  {a.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex items-center gap-4 rounded-2xl border px-5 py-4 backdrop-blur-sm" style={{ background: "rgba(255,255,255,0.05)", borderColor: "rgba(255,255,255,0.12)" }}>
            <div className="relative" style={{ width: 88, height: 88 }}>
              <svg width="88" height="88" viewBox="0 0 88 88" aria-hidden="true">
                <defs>
                  <linearGradient id="orgAdminRing" x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0%" stopColor="#60A5FA" />
                    <stop offset="100%" stopColor="#A78BFA" />
                  </linearGradient>
                </defs>
                <circle cx="44" cy="44" r="37" fill="none" stroke="rgba(255,255,255,0.12)" strokeWidth="9" />
                <circle cx="44" cy="44" r="37" fill="none" stroke="url(#orgAdminRing)" strokeWidth="9"
                  strokeDasharray={`${ringFill} ${ringCirc - ringFill}`}
                  strokeLinecap="round" transform="rotate(-90 44 44)" style={{ transition: "stroke-dasharray 600ms ease" }} />
              </svg>
              <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-[19px] font-extrabold">
                {activeRate == null ? "—" : `${activeRate}%`}
              </div>
            </div>
            <div>
              <p className="text-[14px] font-bold">Active Customer Rate</p>
              <p className="text-[11.5px] font-medium" style={{ color: "rgba(255,255,255,0.6)" }}>Active vs. total customers</p>
            </div>
          </div>
        </div>
      </div>

      <ReadyToInvoice />

      {/* KPI grid */}
      <SectionHeading title="Key Metrics" subtitle="Live snapshot of your billing operations. Select a card to open the details." />
      <div className="mb-8 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3" data-testid="org-kpi-grid">
        {loading && !stats
          ? kpis.map((k) => <KpiCardSkeleton key={k.key} />)
          : kpis.map((kpi) => (
            <KpiCard
              key={kpi.key}
              label={kpi.label}
              value={kpi.value}
              supporting={kpi.supporting}
              icon={kpi.icon}
              tone={kpi.tone}
              badge={kpi.badge}
              progress={kpi.progress}
              progressLabel={kpi.progressLabel}
              onClick={() => navigate(kpi.path)}
            />
          ))}
      </div>

      <DashboardInsights />

      <RecentCustomersTable totalCustomers={totalCustomers} />
    </div>
  );
}
