import { memo, useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, CheckCheck, Check, ChevronRight, Loader2, RefreshCw, Inbox } from "lucide-react";
import { notificationsApi } from "../../service/notificationsService";
import { useLiveNotifications } from "../../service/notificationsLive";
import { formatRelativeTime, formatDisplayDateTime } from "../../utils/billing-helpers";
import { kindStyle, FEED_TABS, categoryOf, inTab } from "./notificationKinds";
import useNow from "./useNow";

const PAGE_SIZE = 25;
const EMPTY_COUNTS = { invoices: 0, payments: 0, subscriptions: 0, other: 0 };

function dayLabel(iso, now) {
  if (!iso) return "Earlier";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "Earlier";
  const start = new Date(now); start.setHours(0, 0, 0, 0);
  const diffDays = Math.floor((start - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 86400000);
  if (diffDays <= 0) return "Today";
  if (diffDays === 1) return "Yesterday";
  if (diffDays < 7) return "This week";
  return "Earlier";
}

const FeedRow = memo(function FeedRow({ n, now, isNew, onOpen, onMark }) {
  const k = kindStyle(n.kind);
  const Icon = k.icon;
  return (
    <li className={`group relative flex items-start gap-3 rounded-xl px-3 py-3 transition-colors hover:bg-slate-50 ${n.read ? "" : "bg-blue-50/50"} ${isNew ? "animate-[pulse_1.2s_ease-out_1]" : ""}`}
      data-testid={`feed-item-${n.id}`}>
      {!n.read && <span className="absolute left-0 top-3 bottom-3 w-0.5 rounded-full bg-blue-600" aria-hidden="true" />}
      <span className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${k.bg} ${k.fg}`} aria-hidden="true">
        <Icon className="h-4 w-4" />
      </span>
      <button type="button" onClick={() => onOpen(n)} className="min-w-0 flex-1 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 rounded-md">
        <span className="flex items-baseline gap-2">
          <span className={`min-w-0 break-words text-[13.5px] ${n.read ? "font-medium text-slate-700" : "font-semibold text-slate-900"}`}>{n.title}</span>
          {!n.read && <span className="sr-only">(unread)</span>}
        </span>
        {n.body && <span className="mt-0.5 block text-xs leading-relaxed text-slate-500">{n.body}</span>}
        <span className="mt-1 flex items-center gap-1.5 text-[11px] text-slate-400">
          <span className={`rounded px-1.5 py-px font-semibold ${k.bg} ${k.fg}`}>{k.label}</span>
          <time dateTime={n.created_at} title={formatDisplayDateTime(n.created_at)}>{formatRelativeTime(n.created_at, now)}</time>
        </span>
      </button>
      <div className="flex shrink-0 items-center gap-1 self-center">
        {!n.read && (
          <button type="button" onClick={() => onMark(n)} aria-label={`Mark "${n.title}" read`} title="Mark read"
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-white hover:text-blue-600 hover:shadow-sm">
            <Check className="h-4 w-4" />
          </button>
        )}
        {n.link && <ChevronRight className="h-4 w-4 text-slate-300 transition group-hover:text-slate-500" aria-hidden="true" />}
      </div>
    </li>
  );
});

/**
 * The caller's full in-app notification feed: live (new notifications and
 * read state from other tabs appear without a reload or refetch), tabbed by
 * category with unread badges, paged with "Load more", grouped by day.
 */
export default function InAppNotificationFeed({ onChange }) {
  const navigate = useNavigate();
  const live = useLiveNotifications(true);
  const now = useNow();
  const [tab, setTab] = useState("all");
  const [items, setItems] = useState([]);
  const [unread, setUnread] = useState(0);
  const [counts, setCounts] = useState(EMPTY_COUNTS);
  const [nextBefore, setNextBefore] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState(null);
  const [freshIds, setFreshIds] = useState(() => new Set());
  const reqRef = useRef(0);
  const topIdRef = useRef(0);       // newest id this feed has accounted for
  const pendingRef = useRef(0);     // local mark-read calls in flight

  const fetchFirst = useCallback(async () => {
    const req = ++reqRef.current;
    try {
      setError(null);
      const res = (await notificationsApi.list({
        limit: PAGE_SIZE,
        unread_only: tab === "unread",
        category: ["all", "unread"].includes(tab) ? undefined : tab,
      })) || {};
      if (req !== reqRef.current) return;
      const fresh = Array.isArray(res.items) ? res.items : [];
      setItems(fresh);
      setUnread(Number(res.unread_count) || 0);
      if (res.unread_by_category) setCounts({ ...EMPTY_COUNTS, ...res.unread_by_category });
      setNextBefore(res.has_more ? res.next_before_id : null);
      topIdRef.current = Math.max(topIdRef.current, fresh[0]?.id || 0);
    } catch (e) {
      if (req === reqRef.current) setError(e?.detail || e?.message || "Couldn't load notifications");
    } finally {
      if (req === reqRef.current) setLoading(false);
    }
  }, [tab]);

  useEffect(() => { setLoading(true); fetchFirst(); }, [fetchFirst]);

  // Live arrivals: merge straight from the shared stream, no refetch.
  useEffect(() => {
    if (!live.ready || loading) return;
    const arrived = live.items.filter((n) => n.id > topIdRef.current);
    if (!arrived.length) return;
    topIdRef.current = Math.max(topIdRef.current, ...arrived.map((n) => n.id));
    const visible = arrived.filter((n) => inTab(n, tab));
    if (visible.length) {
      setItems((prev) => {
        const seen = new Set(prev.map((n) => n.id));
        return [...visible.filter((n) => !seen.has(n.id)), ...prev];
      });
      setFreshIds(new Set(visible.map((n) => n.id)));
    }
    const unreadArrived = arrived.filter((n) => !n.read);
    if (unreadArrived.length) {
      setCounts((c) => {
        const next = { ...c };
        unreadArrived.forEach((n) => { next[categoryOf(n.kind)] += 1; });
        return next;
      });
    }
  }, [live.items, live.ready, loading, tab]);

  // Read state changed in another tab/device: the stream's count is the truth.
  useEffect(() => {
    if (!live.ready || loading || pendingRef.current) return;
    if (live.unreadCount === unread) return;
    if (live.unreadCount === 0) {
      setItems((prev) => (tab === "unread" ? [] : prev.map((n) => ({ ...n, read: true }))));
      setCounts(EMPTY_COUNTS);
      setUnread(0);
    } else if (live.unreadCount < unread) {
      fetchFirst();   // some read elsewhere: re-sync (rare)
    } else {
      setUnread(live.unreadCount);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live.unreadCount, live.ready]);

  const loadMore = async () => {
    if (!nextBefore || loadingMore) return;
    setLoadingMore(true);
    try {
      const res = (await notificationsApi.list({
        limit: PAGE_SIZE, unread_only: tab === "unread", before_id: nextBefore,
        category: ["all", "unread"].includes(tab) ? undefined : tab,
      })) || {};
      const more = Array.isArray(res.items) ? res.items : [];
      setItems((prev) => {
        const seen = new Set(prev.map((n) => n.id));
        return [...prev, ...more.filter((n) => !seen.has(n.id))];
      });
      setNextBefore(res.has_more ? res.next_before_id : null);
    } catch (e) {
      setError(e?.detail || e?.message || "Couldn't load more notifications");
    } finally {
      setLoadingMore(false);
    }
  };

  const markOne = useCallback(async (n) => {
    if (n.read) return;
    setItems((prev) => (tab === "unread" ? prev.filter((x) => x.id !== n.id) : prev.map((x) => (x.id === n.id ? { ...x, read: true } : x))));
    setUnread((u) => Math.max(0, u - 1));
    setCounts((c) => ({ ...c, [categoryOf(n.kind)]: Math.max(0, c[categoryOf(n.kind)] - 1) }));
    pendingRef.current += 1;
    try { await live.markRead(n.id); } finally { pendingRef.current -= 1; }
    onChange?.();
  }, [tab, live, onChange]);

  const open = useCallback((n) => {
    if (!n.read) markOne(n);
    if (n.link) navigate(n.link);
  }, [markOne, navigate]);

  const markAll = async () => {
    setItems((prev) => (tab === "unread" ? [] : prev.map((x) => ({ ...x, read: true }))));
    setUnread(0);
    setCounts(EMPTY_COUNTS);
    pendingRef.current += 1;
    try { await live.markAllRead(); } finally { pendingRef.current -= 1; }
    onChange?.();
  };

  const badgeFor = (id) => (id === "all" ? 0 : id === "unread" ? unread : counts[id] || 0);
  let lastGroup = null;

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
      aria-labelledby="in-app-feed-title" data-testid="in-app-feed">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <h2 id="in-app-feed-title" className="flex items-center gap-2 text-[15px] font-bold text-slate-900">
          <Bell className="h-4 w-4 text-slate-500" aria-hidden="true" /> Activity
          {unread > 0 && <span className="rounded-full bg-red-600 px-2 py-0.5 text-[11px] font-bold text-white">{unread} new</span>}
        </h2>
        <div className="flex items-center gap-1.5">
          <button type="button" onClick={() => { setLoading(true); fetchFirst(); }} aria-label="Refresh notifications" title="Refresh"
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700">
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
          </button>
          {unread > 0 && (
            <button type="button" onClick={markAll}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-700 transition hover:border-blue-200 hover:bg-blue-50 hover:text-blue-700">
              <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" /> Mark all read
            </button>
          )}
        </div>
      </div>

      <div className="flex gap-1 overflow-x-auto border-b border-slate-100 px-3" role="tablist" aria-label="Filter notifications">
        {FEED_TABS.map((t) => {
          const badge = badgeFor(t.id);
          const active = tab === t.id;
          return (
            <button key={t.id} type="button" role="tab" aria-selected={active} onClick={() => setTab(t.id)}
              className={`relative inline-flex shrink-0 items-center gap-1.5 px-3 py-2.5 text-xs font-semibold transition ${active ? "text-blue-700" : "text-slate-500 hover:text-slate-800"}`}>
              {t.label}
              {badge > 0 && (
                <span className={`rounded-full px-1.5 py-px text-[10px] font-bold ${active ? "bg-blue-100 text-blue-700" : "bg-slate-100 text-slate-600"}`}>{badge > 99 ? "99+" : badge}</span>
              )}
              {active && <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-blue-600" aria-hidden="true" />}
            </button>
          );
        })}
      </div>

      <div className="px-2 py-2">
        {loading && items.length === 0 ? (
          <div className="space-y-2 p-2" aria-hidden="true">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="flex items-center gap-3">
                <div className="h-9 w-9 animate-pulse rounded-xl bg-slate-100" />
                <div className="flex-1 space-y-1.5"><div className="h-3 w-2/3 animate-pulse rounded bg-slate-100" /><div className="h-2.5 w-1/3 animate-pulse rounded bg-slate-100" /></div>
              </div>
            ))}
          </div>
        ) : error && items.length === 0 ? (
          <div className="flex flex-col items-center gap-2 px-4 py-10 text-center" role="alert">
            <p className="text-sm text-red-600">{error}</p>
            <button type="button" onClick={() => { setLoading(true); fetchFirst(); }}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">
              <RefreshCw className="h-3 w-3" /> Retry
            </button>
          </div>
        ) : items.length === 0 ? (
          <div className="px-4 py-12 text-center">
            <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-50">
              <Inbox className="h-6 w-6 text-slate-300" />
            </div>
            <p className="text-sm font-semibold text-slate-700">
              {tab === "unread" ? "You're all caught up" : tab === "all" ? "No notifications yet" : "Nothing here yet"}
            </p>
            <p className="mx-auto mt-1 max-w-sm text-xs text-slate-500">
              {tab === "unread"
                ? "No unread notifications. New ones appear here the moment they happen."
                : "Issued invoices, payments, renewals, accepted quotes and email problems will appear here as they happen."}
            </p>
          </div>
        ) : (
          <>
            <ul>
              {items.map((n) => {
                const group = dayLabel(n.created_at, now);
                const header = group !== lastGroup ? group : null;
                lastGroup = group;
                return [
                  header && (
                    <li key={`h-${group}`} className="px-3 pb-1 pt-3 text-[11px] font-bold uppercase tracking-wider text-slate-400" aria-hidden="true">{header}</li>
                  ),
                  <FeedRow key={n.id} n={n} now={now} isNew={freshIds.has(n.id)} onOpen={open} onMark={markOne} />,
                ];
              })}
            </ul>
            {error && <p className="px-3 py-2 text-xs text-red-600" role="alert">{error}</p>}
            {nextBefore && (
              <div className="py-3 text-center">
                <button type="button" onClick={loadMore} disabled={loadingMore}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-4 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60">
                  {loadingMore && <Loader2 className="h-3.5 w-3.5 animate-spin" />} Load more
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
