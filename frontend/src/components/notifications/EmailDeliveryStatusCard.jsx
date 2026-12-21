import { useEffect, useState } from "react";
import { Mail, CheckCircle, AlertTriangle } from "lucide-react";
import { notificationsApi } from "../../service/notificationsService";
import { formatDisplayDateTime } from "../../utils/billing-helpers";

/**
 * Whether outbound email can work (SMTP configured) and how the last send
 * went. With a blank SMTP host every send fails, which was otherwise
 * invisible to the organization.
 */
export default function EmailDeliveryStatusCard() {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    Promise.resolve()
      .then(() => notificationsApi.emailDeliveryStatus())
      .then((r) => setStatus(r || null))
      .catch((e) => setError(e?.detail || e?.message || "Unavailable"));
  }, []);

  const last = status?.last_attempt;
  const failed = last && last.status !== "SENT";

  return (
    <section className="rounded-3xl border border-slate-200 bg-white p-5" aria-labelledby="email-delivery-title">
      <h2 id="email-delivery-title" className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
        <Mail className="h-4 w-4" aria-hidden="true" /> Email delivery status
      </h2>
      {error ? (
        <p className="text-sm text-slate-500">Couldn't load email status: {error}</p>
      ) : !status ? (
        <p className="text-sm text-slate-500">Loading…</p>
      ) : (
        <dl className="space-y-2 text-sm">
          <div className="flex items-center justify-between gap-3">
            <dt className="text-slate-500">Outgoing email (SMTP)</dt>
            <dd className={`inline-flex items-center gap-1 font-medium ${status.smtp_configured ? "text-emerald-700" : "text-red-700"}`}>
              {status.smtp_configured ? <CheckCircle className="h-4 w-4" aria-hidden="true" /> : <AlertTriangle className="h-4 w-4" aria-hidden="true" />}
              {status.smtp_configured ? "Configured" : "Not configured"}
            </dd>
          </div>
          <div className="flex items-start justify-between gap-3">
            <dt className="text-slate-500">Last send</dt>
            <dd className={`text-right ${failed ? "text-red-700" : "text-slate-900"}`}>
              {last ? (
                <>
                  {last.status === "SENT" ? "Delivered" : last.status === "SUPPRESSED" ? "Suppressed" : "Failed"}
                  {" · "}{formatDisplayDateTime(last.at, { zone: true })}
                  {failed && last.reason && <span className="block text-xs">{last.reason}</span>}
                </>
              ) : "No emails sent yet"}
            </dd>
          </div>
          {!status.smtp_configured && (
            <p className="rounded-lg border border-amber-200 bg-amber-50 p-2 text-xs text-amber-800" role="note">
              Invoices, quotes and reminders can't be emailed until SMTP is configured on the platform. Contact Zoiko support.
            </p>
          )}
        </dl>
      )}
    </section>
  );
}
