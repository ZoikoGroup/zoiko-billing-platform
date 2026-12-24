import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, AlertTriangle, ClipboardCheck, HelpCircle, RefreshCw, CheckCheck, Check, Inbox, Loader2 } from "lucide-react";
import {
  getPlatformNotifications,
  markAllPlatformNotificationsRead,
  markPlatformNotificationRead,
} from "../../service/superAdminNotificationsService";
import { PageHeader, Button } from "../../components/billing-ui";
import { ErrorState, Spinner, StatusBadge } from "../../components/billing-shared";
import { formatDateTime } from "./constants";
import { formatRelativeTime, parseInstant } from "../../utils/billing-helpers";
import { useCommandCenter } from "../../context/CommandCenterContext";
import usePolling from "../../hooks/usePolling";

const PAGE_SIZE = 50;
const MAX_LIMIT = 200;
const POLL_MS = 60000;

const TABS = [
  { id: "all", label: "All" },
  { id: "unread", label: "Unread" },
];

const SEVERITY_BADGES = {
  p0: { label: "P0", color: "bg-red-100 text-red-700" },
  p1: { label: "P1", color: "bg-orange-100 text-orange-700" },
  p2: { label: "P2", color: "bg-amber-100 text-amber-700" },
  p3: { label: "P3", color: "bg-slate-100 text-slate-600" },
};

function SeverityBadge({ value }) {
  const option = SEVERITY_BADGES[value] || { label: (value || "").toUpperCase(), color: "bg-slate-100 text-slate-600" };
  return <StatusBadge status={value} options={[{ value, ...option }]} />;
}

// "set_default" -> "Set default"
function humanize(value) {
  const text = String(value || "").replace(/_/g, " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
}

const capped = (n) => (n > 99 ? "99+" : String(n));

function NotificationRow({ n, onOpen, onMarkRead, busy }) {
  const isAttention = n.source === "attention";
  const Icon = isAttention ? AlertTriangle : ClipboardCheck;
  const created = n.created_at ? parseInstant(n.created_at) : null;
  return (
    <li
      data-testid={`notification-${n.key}`}
      className={`group relative flex items-start gap-3 rounded-2xl border p-4 transition-shadow hover:shadow-[0_4px_20px_rgba(0,0,0,0.04)] ${
        n.read ? "border-slate-200 bg-white" : "border-blue-100 bg-blue-50/50"
      }`}
    >
      {!n.read && <span className="absolute left-1.5 top-1/2 h-2 w-2 -translate-y-1/2 rounded-full bg-blue-600" aria-hidden="true" />}
      <span
        className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${isAttention ? "bg-red-50 text-red-600" : "bg-amber-50 text-amber-700"}`}
        aria-hidden="true"
      >
        <Icon className="h-4 w-4" />
      </span>
      <button
        type="button"
        onClick={() => onOpen(n)}
        className="min-w-0 flex-1 text-left focus:outline-none focus-visible:rounded-lg focus-visible:ring-2 focus-visible:ring-brand/40"
      >
        <span className={`flex flex-wrap items-center gap-2 text-[13px] ${n.read ? "font-medium text-slate-700" : "font-semibold text-slate-900"}`}>
          {n.title}
          {!n.read && <span className="sr-only">(unread)</span>}
          {isAttention && n.severity && <SeverityBadge value={n.severity} />}
          {isAttention && n.status && <span className="text-[11px] font-medium text-slate-500">{humanize(n.status)}</span>}
        </span>
        {n.body && <span className="mt-0.5 block text-[12px] text-slate-500 line-clamp-2">{n.body}</span>}
        <span className="mt-1 block text-[11px] text-slate-600">
          {isAttention ? "Attention item" : `Approval waiting for you${n.actor_label || n.actor_email ? ` · requested by ${n.actor_label || n.actor_email}` : ""}`}
          {" · "}
          <time dateTime={n.created_at || undefined} title={created ? formatDateTime(created) : undefined}>
            {formatRelativeTime(created)}
          </time>
          {isAttention && n.occurrence_count > 1 && ` · ${n.occurrence_count} occurrences`}
        </span>
      </button>
      {!n.read && (
        <button
          type="button"
          onClick={() => onMarkRead(n)}
          disabled={busy}
          aria-label={`Mark "${n.title}" as read`}
          title="Mark as read"
          className="shrink-0 rounded-lg p-1.5 text-slate-400 transition hover:bg-white hover:text-blue-700 disabled:opacity-50"
        >
          <Check className="h-4 w-4" />
        </button>
      )}
    </li>
  );
}

// The Super Admin's platform notifications: open attention items and
// approvals waiting for this user (routine audit rows stay on the Audit
// page), with a real per-user read
// state kept server-side (super_admin/notification_feed.py). The top-bar
// bell shows the same unread count.
export default function NotificationsPage() {
  const navigate = useNavigate();
  const commandCenter = useCommandCenter({ required: false });
  const setBellCount = commandCenter?.setNotificationUnreadCount;

  const [tab, setTab] = useState("all");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [feed, setFeed] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [forbidden, setForbidden] = useState(false);
  const [busyKey, setBusyKey] = useState(null);
  const [markingAll, setMarkingAll] = useState(false);
  const seqRef = useRef(0);

  const syncCounts = useCallback((counts) => {
    if (!counts || counts.unread_count == null) return;
    setFeed((f) => (f ? { ...f, unread_count: counts.unread_count } : f));
    setBellCount?.(counts.unread_count);
  }, [setBellCount]);

  const load = useCallback(({ silent = false } = {}) => {
    const seq = ++seqRef.current;
    if (!silent) setLoading(true);
    setError(null);
    return getPlatformNotifications({ unreadOnly: tab === "unread", limit })
      .then((res) => {
        if (seq !== seqRef.current) return;
        setFeed(res);
        setForbidden(false);
        setBellCount?.(Number(res?.unread_count) || 0);
      })
      .catch((e) => {
        if (seq !== seqRef.current) return;
        if (e?.status === 403 || /does not include/i.test(e?.message || "")) {
          setForbidden(true);
        } else {
          setError(e?.message || "Failed to load notifications.");
        }
      })
      .finally(() => {
        if (seq === seqRef.current) setLoading(false);
      });
  }, [tab, limit, setBellCount]);

  useEffect(() => { load(); }, [load]);
  usePolling(() => load({ silent: true }), POLL_MS, { enabled: !forbidden });

  const markRead = async (n) => {
    if (n.read) return;
    setBusyKey(n.key);
    setActionError(null);
    // Optimistic: the row and both counts update at once.
    setFeed((f) => f && {
      ...f,
      items: tab === "unread" ? f.items.filter((x) => x.key !== n.key) : f.items.map((x) => (x.key === n.key ? { ...x, read: true } : x)),
      unread_count: Math.max(0, (f.unread_count || 0) - 1),
    });
    if (feed) setBellCount?.(Math.max(0, (feed.unread_count || 0) - 1));
    try {
      syncCounts(await markPlatformNotificationRead(n.source, n.id));
    } catch (e) {
      setActionError(e?.message || "Couldn't mark the notification as read.");
      load({ silent: true });
    } finally {
      setBusyKey(null);
    }
  };

  const markAllRead = async () => {
    setMarkingAll(true);
    setActionError(null);
    try {
      const counts = await markAllPlatformNotificationsRead();
      setFeed((f) => f && { ...f, items: tab === "unread" ? [] : f.items.map((x) => ({ ...x, read: true })) });
      syncCounts(counts || { unread_count: 0 });
    } catch (e) {
      setActionError(e?.message || "Couldn't mark notifications as read.");
    } finally {
      setMarkingAll(false);
    }
  };

  const openItem = (n) => {
    if (!n.read) markRead(n);
    if (n.link) navigate(n.link);
  };

  const items = feed?.items || [];
  const unread = Number(feed?.unread_count) || 0;
  const total = Number(feed?.total) || 0;
  const canLoadMore = items.length >= limit && limit < MAX_LIMIT;

  const title = (
    <span className="inline-flex flex-wrap items-center gap-2.5">
      Notifications
      {feed && (
        unread > 0 ? (
          <span data-testid="unread-pill" className="rounded-full bg-red-600 px-2.5 py-0.5 text-xs font-bold tracking-normal text-white">
            {capped(unread)} unread
          </span>
        ) : (
          <span data-testid="unread-pill" className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold tracking-normal text-emerald-700">
            All caught up
          </span>
        )
      )}
    </span>
  );

  return (
    <div>
      <PageHeader
        title={title}
        description="Open attention items and approvals waiting for you. Routine changes are on the Audit page. The bell in the top bar shows the same unread count."
        icon={Bell}
        meta={feed ? `${unread} unread · ${total} notification${total === 1 ? "" : "s"}` : null}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" icon={RefreshCw} onClick={() => load()} loading={loading && Boolean(feed)} disabled={loading}>
              Refresh
            </Button>
            <Button variant="primary" icon={CheckCheck} onClick={markAllRead} loading={markingAll} disabled={!feed || unread === 0}>
              Mark all as read
            </Button>
          </div>
        }
      />

      <div className="mt-6">
        {forbidden ? (
          <div className="flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50 p-5 text-sm">
            <HelpCircle size={18} className="mt-0.5 shrink-0 text-amber-500" />
            <p className="text-amber-800">
              Not available — your platform role does not include the triage.read capability. Ask a Platform
              Administrator for access.
            </p>
          </div>
        ) : loading && !feed ? (
          <Spinner />
        ) : error && !feed ? (
          <div className="rounded-2xl border border-red-200 bg-white">
            <ErrorState message={error} onRetry={() => load()} title="Unable to load notifications" />
          </div>
        ) : (
          <section className="rounded-3xl border border-slate-200 bg-white" aria-label="Notifications feed">
            <div className="flex gap-1 border-b border-slate-100 px-3" role="tablist" aria-label="Filter notifications">
              {TABS.map((t) => {
                const active = tab === t.id;
                const badge = t.id === "unread" ? unread : 0;
                return (
                  <button
                    key={t.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => { setTab(t.id); setLimit(PAGE_SIZE); }}
                    className={`relative inline-flex items-center gap-1.5 px-3 py-3 text-sm font-semibold transition ${active ? "text-blue-700" : "text-slate-500 hover:text-slate-800"}`}
                  >
                    {t.label}
                    {badge > 0 && (
                      <span className={`rounded-full px-1.5 py-px text-[10px] font-bold ${active ? "bg-blue-100 text-blue-700" : "bg-red-100 text-red-700"}`}>
                        {capped(badge)}
                      </span>
                    )}
                    {active && <span className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-blue-600" aria-hidden="true" />}
                  </button>
                );
              })}
            </div>

            <div className="p-3 sm:p-4">
              {(error || actionError) && (
                <p role="alert" className="mb-3 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700">
                  {actionError || `Couldn't refresh: ${error} Showing the last loaded feed.`}
                </p>
              )}
              {items.length === 0 ? (
                <div className="px-4 py-12 text-center">
                  <div className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-2xl bg-slate-50">
                    <Inbox className="h-7 w-7 text-slate-300" />
                  </div>
                  <p className="text-sm font-semibold text-slate-700">
                    {tab === "unread" ? "You're all caught up" : "No notifications"}
                  </p>
                  <p className="mx-auto mt-1 max-w-md text-xs text-slate-500">
                    {tab === "unread"
                      ? "No unread notifications. New attention items and platform events appear here as they happen."
                      : "No open attention items and no approvals waiting for you."}
                  </p>
                </div>
              ) : (
                <>
                  <ul className="space-y-2.5">
                    {items.map((n) => (
                      <NotificationRow key={n.key} n={n} onOpen={openItem} onMarkRead={markRead} busy={busyKey === n.key || markingAll} />
                    ))}
                  </ul>
                  {canLoadMore && (
                    <div className="pt-4 text-center">
                      <button
                        type="button"
                        onClick={() => setLimit((l) => Math.min(MAX_LIMIT, l + PAGE_SIZE))}
                        disabled={loading}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-4 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                      >
                        {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />} Load more
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
