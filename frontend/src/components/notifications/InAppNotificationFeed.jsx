import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, CheckCheck } from "lucide-react";
import { notificationsApi } from "../../service/notificationsService";
import { formatRelativeTime } from "../../utils/billing-helpers";

/**
 * The caller's bell notifications (invoice issued, payment received, quote
 * accepted, email failed), newest first, with mark-as-read. Shared by the
 * org-admin and billing-admin notifications pages.
 */
export default function InAppNotificationFeed({ onChange }) {
  const navigate = useNavigate();
  const [data, setData] = useState({ items: [], unread_count: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setError(null);
      setData((await notificationsApi.list({ limit: 50 })) || { items: [], unread_count: 0 });
    } catch (e) {
      setError(e?.detail || e?.message || "Couldn't load notifications");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const open = async (n) => {
    if (!n.read) {
      try { await notificationsApi.markRead(n.id); } catch { /* still navigate */ }
      onChange?.();
    }
    if (n.link) navigate(n.link);
    else load();
  };

  const markAll = async () => {
    try { await notificationsApi.markAllRead(); } catch { /* ignore */ }
    onChange?.();
    load();
  };

  return (
    <section className="rounded-3xl border border-slate-200 bg-white p-5" aria-labelledby="in-app-feed-title">
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 id="in-app-feed-title" className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <Bell className="h-4 w-4" aria-hidden="true" /> Activity
          {data.unread_count > 0 && (
            <span className="rounded-full bg-red-600 px-2 py-0.5 text-[11px] font-bold text-white">{data.unread_count} new</span>
          )}
        </h2>
        {data.unread_count > 0 && (
          <button type="button" onClick={markAll} className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:text-brand-hover">
            <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" /> Mark all read
          </button>
        )}
      </div>
      {loading ? (
        <p className="text-sm text-slate-500">Loading…</p>
      ) : error ? (
        <p className="text-sm text-red-600" role="alert">{error}</p>
      ) : data.items.length === 0 ? (
        <p className="text-sm text-slate-500">No notifications yet. Issued invoices, payments and accepted quotes will appear here.</p>
      ) : (
        <ul className="divide-y divide-slate-100">
          {data.items.map((n) => (
            <li key={n.id}>
              <button type="button" onClick={() => open(n)}
                className={`flex w-full items-start gap-3 py-3 text-left hover:bg-slate-50 ${n.read ? "" : "font-medium"}`}>
                <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.read ? "bg-transparent" : "bg-brand-600"}`} aria-hidden="true" />
                <span className="min-w-0 flex-1">
                  <span className="block text-sm text-slate-900">{n.title}</span>
                  {n.body && <span className="block text-xs text-slate-500">{n.body}</span>}
                </span>
                <span className="shrink-0 text-xs text-slate-400">{formatRelativeTime(n.created_at)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
