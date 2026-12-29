import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, ChevronRight, FileText, Hourglass, RefreshCw, ScrollText, ShieldCheck } from "lucide-react";
import { notificationsApi } from "../../service/notificationsService";
import { useLiveNotifications } from "../../service/notificationsLive";
import { formatDisplayCurrency, formatDisplayDate } from "../../utils/billing-helpers";
import InAppNotificationFeed from "./InAppNotificationFeed";
import EmailDeliveryStatusCard from "./EmailDeliveryStatusCard";
import EditorOnly from "../EditorOnly";
import { getStoredUser } from "../../api/client";
import { mayFollowLink } from "../../config/roles";

function money(amount, currency) {
  return formatDisplayCurrency(amount, currency || undefined);
}

function totalsLabel(totals) {
  if (!totals?.length) return null;
  return totals.map((t) => money(t.amount, t.currency)).join(" + ");
}

function Stat({ label, value, sub, icon: Icon, tone, onClick, loading }) {
  return (
    <button type="button" onClick={onClick} disabled={!onClick}
      className="group flex min-w-0 items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4 text-left shadow-[0_1px_2px_rgba(15,23,42,0.04)] transition enabled:hover:-translate-y-px enabled:hover:shadow-md disabled:cursor-default">
      <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${tone}`} aria-hidden="true"><Icon className="h-5 w-5" /></span>
      <span className="min-w-0">
        <span className="block text-[11px] font-semibold uppercase tracking-wider text-slate-500">{label}</span>
        {loading ? <span className="mt-1 block h-5 w-12 animate-pulse rounded bg-slate-100" /> : (
          <span className="block truncate text-lg font-extrabold text-slate-900">{value}</span>
        )}
        {sub && !loading && <span className="block truncate text-[11px] text-slate-500">{sub}</span>}
      </span>
    </button>
  );
}

function PanelSection({ title, icon: Icon, tone, count, actionLabel, onAction, children }) {
  return (
    <div className="border-t border-slate-100 first:border-t-0">
      <div className="flex items-center justify-between gap-2 px-4 pb-1.5 pt-3">
        <p className="flex items-center gap-2 text-xs font-bold text-slate-700">
          <span className={`flex h-6 w-6 items-center justify-center rounded-lg ${tone}`} aria-hidden="true"><Icon className="h-3.5 w-3.5" /></span>
          {title}
          {count > 0 && <span className="rounded-full bg-slate-100 px-1.5 py-px text-[10px] font-bold text-slate-600">{count}</span>}
        </p>
        {onAction && count > 0 && (
          <button type="button" onClick={onAction} className="text-[11px] font-semibold text-blue-600 hover:underline">{actionLabel}</button>
        )}
      </div>
      <ul className="pb-2">{children}</ul>
    </div>
  );
}

function PanelRow({ title, meta, right, rightTone = "text-slate-700", onClick }) {
  return (
    <li>
      <button type="button" onClick={onClick} className="flex w-full items-center gap-2 px-4 py-2 text-left transition hover:bg-slate-50">
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-semibold text-slate-800">{title}</span>
          {meta && <span className="block truncate text-[11px] text-slate-500">{meta}</span>}
        </span>
        {right && <span className={`shrink-0 text-xs font-bold tabular-nums ${rightTone}`}>{right}</span>}
        <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-300" aria-hidden="true" />
      </button>
    </li>
  );
}

/**
 * The notifications page for org users (org_admin and billing_admin share
 * it): summary tiles, the live activity feed, and a "Needs attention" panel
 * of real billing signals from one lightweight request
 * (GET /api/notifications/attention).
 */
export default function NotificationsCenter({ header }) {
  const navigate = useNavigate();
  const mayOpen = (href) => mayFollowLink(getStoredUser()?.role, href);          // no tile leads to a page that is refused (item 127)
  const live = useLiveNotifications(true);
  const [attention, setAttention] = useState(null);
  const [attentionError, setAttentionError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadAttention = useCallback(async () => {
    setRefreshing(true);
    try {
      setAttentionError(null);
      setAttention(await notificationsApi.attention());
    } catch (e) {
      setAttentionError(e?.detail || e?.message || "Couldn't load alerts");
    } finally {
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { loadAttention(); }, [loadAttention]);

  const loadingAttention = !attention && !attentionError;
  const overdue = attention?.overdue;
  const expiring = attention?.expiring_contracts;
  const aging = attention?.aging_alerts || [];
  const agingCount = aging.reduce((s, b) => s + (Number(b.count) || 0), 0);
  const allClear = attention && !overdue?.count && !expiring?.count && !agingCount;

  return (
    <div className="space-y-5" data-testid="notifications-center">
      {header}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Unread" value={live.ready ? live.unreadCount : "—"} loading={!live.ready}
          sub={live.status === "live" ? "Live updates on" : "Connecting…"} icon={ShieldCheck}
          tone="bg-blue-50 text-blue-600" />
        <Stat label="Overdue invoices" value={overdue?.count ?? "—"} loading={loadingAttention}
          sub={totalsLabel(overdue?.totals) ? `${totalsLabel(overdue.totals)} outstanding` : "None outstanding"}
          icon={FileText} tone="bg-red-50 text-red-600" onClick={() => navigate("/billing/invoices?status=overdue")} />
        <Stat label="Contracts expiring" value={expiring?.count ?? "—"} loading={loadingAttention}
          sub={`Within ${expiring?.within_days ?? 30} days`} icon={ScrollText} tone="bg-amber-50 text-amber-600"
          onClick={mayOpen("/billing/contracts") ? () => navigate("/billing/contracts") : undefined} />
        <Stat label="30+ days past due" value={agingCount} loading={loadingAttention}
          sub={attention?.aging_overdue_total != null ? `${money(attention.aging_overdue_total, attention.base_currency)} overdue in total` : ""}
          icon={Hourglass} tone="bg-violet-50 text-violet-600" onClick={mayOpen("/billing/collections-receivables") ? () => navigate("/billing/collections-receivables") : undefined} />
      </div>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        <div className="min-w-0 xl:col-span-2">
          <InAppNotificationFeed />
        </div>

        <aside className="space-y-5">
          <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]" aria-labelledby="attention-title" data-testid="attention-panel">
            <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3.5">
              <h2 id="attention-title" className="flex items-center gap-2 text-[15px] font-bold text-slate-900">
                <AlertTriangle className="h-4 w-4 text-amber-500" aria-hidden="true" /> Needs attention
              </h2>
              <button type="button" onClick={loadAttention} aria-label="Refresh alerts" className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700">
                <RefreshCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
              </button>
            </div>
            {loadingAttention ? (
              <div className="space-y-2 p-4" aria-hidden="true">{[0, 1, 2].map((i) => <div key={i} className="h-10 animate-pulse rounded-lg bg-slate-100" />)}</div>
            ) : attentionError && !attention ? (
              <div className="p-4 text-sm text-red-600" role="alert">
                {attentionError} <button type="button" className="ml-1 font-semibold underline" onClick={loadAttention}>Retry</button>
              </div>
            ) : allClear ? (
              <div className="px-4 py-8 text-center">
                <ShieldCheck className="mx-auto mb-2 h-7 w-7 text-emerald-500" />
                <p className="text-sm font-semibold text-slate-800">All clear</p>
                <p className="mt-1 text-xs text-slate-500">No overdue invoices, expiring contracts or long-aged balances.</p>
              </div>
            ) : (
              <div>
                {overdue?.count > 0 && (
                  <PanelSection title="Overdue invoices" icon={FileText} tone="bg-red-50 text-red-600" count={overdue.count}
                    actionLabel="View all" onAction={() => navigate("/billing/invoices?status=overdue")}>
                    {overdue.items.map((inv) => (
                      <PanelRow key={inv.id} onClick={() => navigate(`/billing/invoices/${inv.id}`)}
                        title={inv.invoice_number || `Invoice #${inv.id}`}
                        meta={[inv.customer_name, inv.days_overdue != null ? `${inv.days_overdue} day${inv.days_overdue === 1 ? "" : "s"} overdue` : null].filter(Boolean).join(" · ")}
                        right={money(inv.balance_due, inv.currency)} rightTone="text-red-700" />
                    ))}
                  </PanelSection>
                )}
                {expiring?.count > 0 && (
                  <PanelSection title="Contracts expiring" icon={ScrollText} tone="bg-amber-50 text-amber-600" count={expiring.count}
                    actionLabel={mayOpen("/billing/contracts") ? "View all" : null} onAction={() => navigate("/billing/contracts")}>
                    {expiring.items.map((c) => (
                      <PanelRow key={c.id} onClick={mayOpen("/billing/contracts") ? () => navigate(`/billing/contracts/${c.id}`) : undefined}
                        title={c.contract_number || c.contract_name || `Contract #${c.id}`}
                        meta={[c.customer_name, c.end_date ? `Ends ${formatDisplayDate(c.end_date)}` : null].filter(Boolean).join(" · ")}
                        right={c.days_left != null ? (c.days_left <= 0 ? "Today" : `${c.days_left}d`) : null}
                        rightTone={c.days_left != null && c.days_left <= 7 ? "text-red-700" : "text-amber-700"} />
                    ))}
                  </PanelSection>
                )}
                {agingCount > 0 && (
                  <PanelSection title="Aged receivables" icon={Hourglass} tone="bg-violet-50 text-violet-600" count={agingCount}
                    actionLabel={mayOpen("/billing/collections-receivables") ? "Collections" : null} onAction={() => navigate("/billing/collections-receivables")}>
                    {aging.map((b) => (
                      <PanelRow key={b.key} onClick={mayOpen("/billing/collections-receivables") ? () => navigate("/billing/collections-receivables") : undefined}
                        title={`${b.count} invoice${b.count === 1 ? "" : "s"} ${b.bucket} past due`}
                        right={money(b.total_amount, attention.base_currency)} rightTone="text-violet-700" />
                    ))}
                  </PanelSection>
                )}
              </div>
            )}
          </section>

          <EditorOnly><EmailDeliveryStatusCard /></EditorOnly>
        </aside>
      </div>
    </div>
  );
}
