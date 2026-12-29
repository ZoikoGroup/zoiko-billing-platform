import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Bell, CheckCheck, X } from "lucide-react";
import { useLiveNotifications, onNewNotifications } from "../../service/notificationsLive";
import { formatRelativeTime } from "../../utils/billing-helpers";
import { kindStyle } from "./notificationKinds";

const PREVIEW_COUNT = 8;
const TOAST_MS = 6000;
const MAX_TOASTS = 3;

function NotificationRow({ n, onOpen, compact = false }) {
  const k = kindStyle(n.kind);
  const Icon = k.icon;
  return (
    <button type="button" onClick={() => onOpen(n)} data-testid={`bell-item-${n.id}`}
      className={`flex w-full items-start gap-3 px-4 py-3 text-left transition-colors hover:bg-slate-50 focus:bg-slate-50 focus:outline-none ${n.read ? "" : "bg-blue-50/40"}`}>
      <span className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${k.bg} ${k.fg}`} aria-hidden="true">
        <Icon className="h-4 w-4" />
      </span>
      <span className="min-w-0 flex-1">
        <span className={`line-clamp-2 break-words text-[13px] ${n.read ? "font-medium text-slate-700" : "font-semibold text-slate-900"}`}>{n.title}</span>
        {n.body && <span className={`block text-xs text-slate-500 ${compact ? "truncate" : "line-clamp-2"}`}>{n.body}</span>}
        <span className="mt-0.5 block text-[11px] text-slate-400">{formatRelativeTime(n.created_at)}</span>
      </span>
      {!n.read && <span className="mt-2 h-2 w-2 shrink-0 rounded-full bg-blue-600" aria-label="Unread" />}
    </button>
  );
}

/**
 * Top-bar bell for org users: live unread badge, a dropdown of the latest
 * notifications with mark-as-read, and a toast when a new one arrives.
 */
export default function NotificationBell({ feedHref }) {
  const navigate = useNavigate();
  const { unreadCount, items, ready, status, markRead, markAllRead } = useLiveNotifications(true);
  const [open, setOpen] = useState(false);
  const [toasts, setToasts] = useState([]);
  const wrapRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => { if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);

  useEffect(() => onNewNotifications((fresh) => {
    setToasts((t) => [...fresh.slice(0, MAX_TOASTS).map((n) => ({ ...n, toastAt: Date.now() })), ...t].slice(0, MAX_TOASTS));
  }), []);

  useEffect(() => {
    if (!toasts.length) return undefined;
    const id = setTimeout(() => {
      const cutoff = Date.now() - TOAST_MS;
      setToasts((t) => t.filter((x) => x.toastAt > cutoff));
    }, 1000);
    return () => clearTimeout(id);
  }, [toasts]);

  const openItem = (n) => {
    setOpen(false);
    setToasts((t) => t.filter((x) => x.id !== n.id));
    if (!n.read) markRead(n.id);
    if (n.link) navigate(n.link);
  };

  const preview = items.slice(0, PREVIEW_COUNT);
  const badge = unreadCount > 99 ? "99+" : unreadCount;
  const label = unreadCount > 0 ? `Notifications (${unreadCount} unread)` : "Notifications";

  return (
    <div className="relative" ref={wrapRef}>
      <button type="button" onClick={() => setOpen((v) => !v)} aria-label={label} aria-haspopup="dialog" aria-expanded={open}
        className="relative p-3 sm:p-2 rounded-full text-gray-500 hover:text-gray-900 hover:bg-gray-100 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500">
        <Bell size={20} />
        {unreadCount > 0 && (
          <span data-testid="bell-badge" className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold leading-none text-white">
            {badge}
          </span>
        )}
      </button>

      {open && (
        <div role="dialog" aria-label="Notifications"
          className="absolute right-0 z-50 mt-2 w-96 max-sm:fixed max-sm:inset-x-3 max-sm:top-16 max-sm:mt-0 max-sm:w-auto overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl">
          <div className="flex items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
            <div className="flex items-center gap-2">
              <p className="text-sm font-bold text-slate-900">Notifications</p>
              {unreadCount > 0 && <span className="rounded-full bg-red-600 px-2 py-0.5 text-[10px] font-bold text-white">{unreadCount} new</span>}
              <span title={status === "live" ? "Live updates on" : "Reconnecting — updates may be delayed"}
                className={`h-1.5 w-1.5 rounded-full ${status === "live" ? "bg-emerald-500" : "bg-amber-400"}`} data-testid="bell-status" />
            </div>
            {unreadCount > 0 && (
              <button type="button" onClick={markAllRead} className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:underline">
                <CheckCheck className="h-3.5 w-3.5" /> Mark all read
              </button>
            )}
          </div>
          <div className="max-h-[26rem] divide-y divide-slate-100 overflow-y-auto">
            {!ready ? (
              <div className="space-y-2 p-4" aria-hidden="true">
                {[0, 1, 2].map((i) => <div key={i} className="h-12 animate-pulse rounded-lg bg-slate-100" />)}
              </div>
            ) : preview.length === 0 ? (
              <div className="px-4 py-10 text-center">
                <Bell className="mx-auto mb-2 h-6 w-6 text-slate-300" />
                <p className="text-sm font-semibold text-slate-700">You're all caught up</p>
                <p className="mt-1 text-xs text-slate-500">Invoices, payments, quotes and email problems will appear here as they happen.</p>
              </div>
            ) : preview.map((n) => <NotificationRow key={n.id} n={n} onOpen={openItem} />)}
          </div>
          <Link to={feedHref} onClick={() => setOpen(false)}
            className="block border-t border-slate-100 px-4 py-2.5 text-center text-xs font-semibold text-blue-600 hover:bg-slate-50">
            View all notifications
          </Link>
        </div>
      )}

      {toasts.length > 0 && (
        <div className="pointer-events-none fixed right-4 top-20 z-[60] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2" aria-live="polite" role="status">
          {toasts.map((n) => (
            <div key={n.id} className="pointer-events-auto relative overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lg" data-testid={`toast-${n.id}`}>
              <NotificationRow n={n} onOpen={openItem} compact />
              <button type="button" aria-label="Dismiss" onClick={() => setToasts((t) => t.filter((x) => x.id !== n.id))}
                className="absolute right-1.5 top-1.5 rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
