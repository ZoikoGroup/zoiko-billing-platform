import React, { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, HelpCircle, Info, Mail, RefreshCw, Send, XCircle } from "lucide-react";
import {
  getEmailDeliveryOverview,
  listEmailDeliveryFailures,
  resendEmailDeliveryFailure,
  sendSmtpTestEmail,
} from "../../service/commandCenterService";
import { PageHeader, DataTable, Button, SectionCard, Modal, Field, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { ErrorState, EmptyState, StatusBadge, Pagination, SuccessMessage } from "../../components/billing-shared";
import { formatDateTime } from "./constants";
import EmailRecentSection from "./EmailRecentSection";
import { describeEmail, explainFailure, explainNoResend, parseServerDate } from "./emailDeliveryText";

/**
 * B3 — real operational visibility into email/SMTP delivery health.
 *
 * Data source: CommunicationAuditLog (every send attempt is logged there —
 * see email_delivery_service.py). Known limitation, surfaced here rather
 * than hidden: the audit log does not store the full render context of a
 * send, so "resend" only works for template families this codebase already
 * has a proper business-record resend path for (invoice / credit note /
 * refund / write-off). Everything else shows as "can't resend".
 */

const PAGE_SIZE = 20;

// "Suppressed" is the log's word; to an operator it means we chose not to send.
const EMAIL_STATUS_OPTIONS = [
  { value: "FAILED", label: "Failed", color: "bg-red-100 text-red-700" },
  { value: "SUPPRESSED", label: "Blocked", color: "bg-amber-100 text-amber-700" },
];

const fmtWhen = (value) => formatDateTime(parseServerDate(value));

const HEALTH_META = {
  healthy: {
    label: "Working",
    icon: CheckCircle2,
    card: "border-emerald-200 bg-emerald-50/60",
    text: "text-emerald-700",
    detail: "Most recent emails are going out. Older failures below may already be fixed.",
  },
  degraded: {
    label: "Having problems",
    icon: XCircle,
    card: "border-red-200 bg-red-50/60",
    text: "text-red-700",
    detail: "More than half of the last 20 emails failed. The failures below say why. This is also raised in Triage & Attention.",
  },
  unknown: {
    label: "Not enough data",
    icon: HelpCircle,
    card: "border-slate-200 bg-white",
    text: "text-slate-600",
    detail: "Too few recent emails to tell. Send a test email to check the email server now.",
  },
};

// Every send attempt ends in exactly one of these, so the rows add up to the
// total — the old card showed Attempts 48 / Sent 22 / Failed 1 and left the
// other 25 in a footnote, which read as if numbers were missing.
const OUTCOMES = [
  { key: "sent", label: "Delivered", help: "Handed to the email server successfully.", bar: "bg-emerald-500", text: "text-emerald-700" },
  { key: "failed", label: "Failed", help: "The email server refused or errored.", bar: "bg-red-500", text: "text-red-600" },
  { key: "suppressed", label: "Blocked", help: "Deliberately not sent (bounced or unsubscribed address).", bar: "bg-amber-400", text: "text-amber-700" },
  { key: "duplicate", label: "Skipped, already sent", help: "The same email had already gone out, so it wasn't sent twice.", bar: "bg-slate-300", text: "text-slate-600" },
  { key: "superseded", label: "Skipped, replaced", help: "A newer version of the email was sent instead.", bar: "bg-slate-200", text: "text-slate-600" },
  { key: "queued", label: "Waiting to send", help: "Queued and not attempted yet.", bar: "bg-sky-400", text: "text-sky-700" },
];

function VolumeStatCard({ title, stats }) {
  const problems = stats ? stats.failed + stats.suppressed : 0;
  const highFailure = stats?.failure_rate_pct != null && stats.failure_rate_pct > 10;
  const total = stats?.total_attempts || 0;
  return (
    <div className="kpi-card kpi-wash p-5" style={{ "--kpi": problems === 0 ? "#059669" : highFailure ? "#dc2626" : "#d97706" }}>
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-800">{title}</h3>
        {stats && (
          <span
            className={`rounded-full px-2 py-0.5 text-xs font-bold ${
              stats.failed === 0 ? "bg-emerald-50 text-emerald-700" : highFailure ? "bg-red-100 text-red-700" : "bg-amber-50 text-amber-800"
            }`}
          >
            {stats.failed === 0 ? "No failures" : `${stats.failed} failed (${stats.failure_rate_pct}%)`}
          </span>
        )}
      </div>
      {!stats ? (
        <p className="mt-3 text-sm text-slate-500">Unavailable</p>
      ) : total === 0 ? (
        <p className="mt-3 text-sm text-slate-500">No emails were attempted in this period.</p>
      ) : (
        <>
          <p className="mt-3 text-sm text-slate-600">
            <strong className="text-2xl font-extrabold text-slate-900">{total}</strong>{" "}
            {total === 1 ? "email" : "emails"} attempted
            {problems === 0 ? " — all went out or were safely skipped." : ""}
          </p>
          <div className="mt-3 flex h-2 w-full overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
            {OUTCOMES.map((o) =>
              stats[o.key] > 0 ? <div key={o.key} className={o.bar} style={{ width: `${(stats[o.key] / total) * 100}%` }} /> : null
            )}
          </div>
          <dl className="mt-3 space-y-1.5">
            {OUTCOMES.filter((o) => stats[o.key] > 0 || o.key === "sent" || o.key === "failed").map((o) => (
              <div key={o.key} className="flex items-center justify-between gap-3 text-xs" title={o.help}>
                <dt className="flex items-center gap-2 text-slate-600">
                  <span className={`h-2 w-2 shrink-0 rounded-full ${o.bar}`} aria-hidden="true" />
                  {o.label}
                </dt>
                <dd className={`font-semibold tabular-nums ${stats[o.key] > 0 ? o.text : "text-slate-400"}`}>{stats[o.key]}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </div>
  );
}

function TestEmailModal({ open, onClose }) {
  const [recipient, setRecipient] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);

  useEffect(() => {
    if (open) setResult(null);
  }, [open]);

  async function handleSubmit(e) {
    e.preventDefault();
    setBusy(true);
    setResult(null);
    try {
      const res = await sendSmtpTestEmail(recipient.trim());
      setResult({ ok: Boolean(res?.success), message: res?.message || (res?.success ? "Test email sent." : "Test email failed.") });
    } catch (err) {
      setResult({ ok: false, message: err?.message || "Test email failed." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Send a test email"
      description="Sends one message right now using the platform's current email server (SMTP) settings."
      icon={Send}
      size="sm"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>Close</Button>
          <Button type="submit" form="smtp-test-form" variant="primary" icon={Send} loading={busy} disabled={!recipient.trim()}>
            Send test
          </Button>
        </>
      }
    >
      <form id="smtp-test-form" onSubmit={handleSubmit} className="space-y-4">
        <Field label="Recipient email" htmlFor="smtp-test-recipient" required>
          <input
            id="smtp-test-recipient"
            type="email"
            required
            value={recipient}
            onChange={(e) => setRecipient(e.target.value)}
            placeholder="you@example.com"
            className={FORM_CONTROL_CLASS}
          />
        </Field>
        {result && (
          <div
            role={result.ok ? "status" : "alert"}
            className={`flex items-start gap-2 rounded-lg border px-3 py-2 text-xs ${
              result.ok ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-red-200 bg-red-50 text-red-700"
            }`}
          >
            {result.ok ? <CheckCircle2 size={14} className="mt-0.5 shrink-0" /> : <AlertTriangle size={14} className="mt-0.5 shrink-0" />}
            <span className="break-words">{result.message}</span>
          </div>
        )}
      </form>
    </Modal>
  );
}

const orgLabel = (r) => r.organization_name || (r.organization_id ? `Org #${r.organization_id}` : "Platform email (no organization)");

function FailureDetailModal({ row, onClose, onResend, resending }) {
  if (!row) return null;
  const raw = row.error_message || row.suppression_reason;
  const { cause, fix } = explainFailure(row);
  return (
    <Modal
      open
      onClose={onClose}
      title={row.status === "SUPPRESSED" ? "Email blocked" : "Email failed"}
      description={`${describeEmail(row)} to ${row.recipient}`}
      icon={Mail}
      size="md"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Close</Button>
          {row.resendable && (
            <Button variant="primary" icon={Send} loading={resending} onClick={() => onResend(row)}>
              Resend
            </Button>
          )}
        </>
      }
    >
      <div className="space-y-4">
        <div className={`rounded-2xl border p-4 ${row.status === "SUPPRESSED" ? "border-amber-200 bg-amber-50/60" : "border-red-100 bg-red-50/60"}`}>
          <p className="text-sm font-semibold text-slate-900">{cause}</p>
          <p className="mt-1 text-sm leading-6 text-slate-700">
            <span className="font-semibold">What to do: </span>
            {fix}
          </p>
        </div>

        <dl className="grid grid-cols-1 gap-x-6 gap-y-3 rounded-2xl border border-slate-100 bg-slate-50 p-4 text-xs sm:grid-cols-2">
          <div>
            <dt className="font-semibold text-slate-500">Status</dt>
            <dd className="mt-1"><StatusBadge status={row.status} options={EMAIL_STATUS_OPTIONS} /></dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-500">When</dt>
            <dd className="mt-1 text-slate-800">{fmtWhen(row.sent_at)}</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-500">Recipient</dt>
            <dd className="mt-1 break-all text-slate-800">{row.recipient}</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-500">Organization</dt>
            <dd className="mt-1 text-slate-800">{orgLabel(row)}</dd>
          </div>
        </dl>

        {!row.resendable && (
          <p className="flex items-start gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs leading-5 text-slate-600">
            <Info size={14} className="mt-0.5 shrink-0 text-slate-400" />
            {explainNoResend(row)}
          </p>
        )}

        <details className="rounded-xl border border-slate-200 bg-white">
          <summary className="cursor-pointer px-3 py-2 text-xs font-semibold text-slate-600">Technical details</summary>
          <div className="space-y-3 border-t border-slate-100 px-3 py-3 text-xs">
            <div>
              <p className="font-semibold text-slate-500">{row.error_message ? "Error from the email server" : "Suppression reason"}</p>
              <pre className="mt-1 max-h-56 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-2 leading-5 text-slate-700">
                {raw || "No reason recorded."}
              </pre>
            </div>
            <p className="text-slate-500">
              Event <span className="font-mono text-slate-700">{row.event_name}</span> · Template{" "}
              <span className="font-mono text-slate-700">{row.template_id}</span>
            </p>
            {!row.resendable && row.resend_note && <p className="leading-5 text-slate-500">{row.resend_note}</p>}
          </div>
        </details>
      </div>
    </Modal>
  );
}

export default function EmailDeliveryPage() {
  const [overview, setOverview] = useState(null);
  const [overviewError, setOverviewError] = useState(null);
  const [failures, setFailures] = useState(null);
  const [failuresError, setFailuresError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [resendingId, setResendingId] = useState(null);
  const [notice, setNotice] = useState("");
  const [resendError, setResendError] = useState("");
  const [selected, setSelected] = useState(null);
  const [testOpen, setTestOpen] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    Promise.allSettled([
      getEmailDeliveryOverview(),
      listEmailDeliveryFailures((page - 1) * PAGE_SIZE, PAGE_SIZE),
    ]).then(([overviewRes, failuresRes]) => {
      if (overviewRes.status === "fulfilled") {
        setOverview(overviewRes.value);
        setOverviewError(null);
      } else {
        setOverviewError(overviewRes.reason?.message || "Failed to load email delivery overview.");
      }
      if (failuresRes.status === "fulfilled") {
        setFailures(failuresRes.value);
        setFailuresError(null);
      } else {
        setFailuresError(failuresRes.reason?.message || "Failed to load recent failures.");
      }
      setLoading(false);
    });
  }, [page]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleResend(row) {
    setResendingId(row.id);
    setResendError("");
    setNotice("");
    try {
      const res = await resendEmailDeliveryFailure(row.id);
      // A 200 with success:false is still a failed resend — never paint it green.
      if (res && res.success === false) {
        setResendError(res.message || `Resend to ${row.recipient} failed.`);
      } else {
        setNotice(res?.message || `Resend triggered for ${row.recipient}.`);
        setSelected(null);
        load();
      }
    } catch (err) {
      setResendError(err?.message || "Resend failed.");
    } finally {
      setResendingId(null);
    }
  }

  const totalPages = failures ? Math.max(1, Math.ceil(failures.total / PAGE_SIZE)) : 1;
  const rows = useMemo(() => failures?.items || [], [failures]);

  // When most of the listed failures share one cause (in practice: the SMTP
  // login being rejected), say so once above the table instead of leaving the
  // operator to read the same raw error twenty times.
  const commonCause = useMemo(() => {
    if (rows.length < 2) return null;
    const tally = new Map();
    for (const r of rows) {
      const ex = explainFailure(r);
      const entry = tally.get(ex.key) || { ...ex, count: 0 };
      entry.count += 1;
      tally.set(ex.key, entry);
    }
    const top = [...tally.values()].sort((a, b) => b.count - a.count)[0];
    return top.count / rows.length >= 0.5 ? top : null;
  }, [rows]);

  const columns = [
    {
      key: "recipient",
      label: "Sent to",
      render: (r) => (
        <span className="block min-w-0">
          <span className="block truncate font-medium text-slate-800">{r.recipient}</span>
          <span className="block truncate text-[11px] text-slate-500">{orgLabel(r)}</span>
        </span>
      ),
    },
    {
      key: "event_name",
      label: "Email",
      hideBelow: "lg",
      render: (r) => <span className="block text-xs text-slate-700">{describeEmail(r)}</span>,
    },
    { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} options={EMAIL_STATUS_OPTIONS} /> },
    {
      key: "reason",
      label: "What went wrong",
      hideBelow: "md",
      render: (r) => (
        <span className="text-xs text-slate-700" title={r.error_message || r.suppression_reason || ""}>
          {explainFailure(r).cause}
        </span>
      ),
    },
    { key: "sent_at", label: "When", render: (r) => <span className="whitespace-nowrap text-xs text-slate-500">{fmtWhen(r.sent_at)}</span> },
    {
      key: "actions",
      label: "",
      width: 130,
      render: (r) =>
        r.resendable ? (
          <Button
            size="sm"
            variant="secondary"
            icon={Send}
            loading={resendingId === r.id}
            disabled={resendingId !== null}
            onClick={(e) => {
              e.stopPropagation();
              handleResend(r);
            }}
          >
            Resend
          </Button>
        ) : (
          <span className="inline-flex items-center gap-1 text-[11px] text-slate-400" title={explainNoResend(r)}>
            <Info size={12} /> Can't resend
          </span>
        ),
    },
  ];

  const health = overview?.smtp_health || "unknown";
  const healthMeta = HEALTH_META[health] || HEALTH_META.unknown;
  const HealthIcon = healthMeta.icon;
  const updatedAt = parseServerDate(overview?.generated_at);

  return (
    <div>
      <PageHeader
        title="Email Delivery"
        description="Is the platform's email going out? See how many emails were sent recently, which ones didn't go out and why, and resend them where possible."
        icon={Mail}
        accent="brand"
        meta={updatedAt ? `Updated ${formatDateTime(updatedAt)}` : null}
        actions={
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" icon={Send} onClick={() => setTestOpen(true)}>
              Send test email
            </Button>
            <Button variant="secondary" icon={RefreshCw} onClick={load} loading={loading}>
              Refresh
            </Button>
          </div>
        }
      />

      {notice && <div className="mt-4"><SuccessMessage message={notice} onDismiss={() => setNotice("")} /></div>}
      {resendError && (
        <div role="alert" className="mt-4 flex items-start justify-between gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <span className="flex items-start gap-2"><AlertTriangle size={16} className="mt-0.5 shrink-0" /> {resendError}</span>
          <button type="button" onClick={() => setResendError("")} className="shrink-0 text-xs font-semibold hover:text-red-900">
            Dismiss
          </button>
        </div>
      )}

      <div className="mt-6 space-y-6">
        {overviewError ? (
          <SectionCard variant="standard">
            <ErrorState title="Unable to load email delivery overview" message={overviewError} onRetry={load} />
          </SectionCard>
        ) : (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className={`rounded-2xl border p-5 ${healthMeta.card}`}>
              <h3 className="text-sm font-semibold text-slate-800">Email server (SMTP)</h3>
              {loading && !overview ? (
                <div className="mt-3 h-8 w-32 animate-pulse rounded-lg bg-slate-200/70" aria-hidden="true" />
              ) : (
                <p className={`mt-3 flex items-center gap-2 text-xl font-extrabold ${healthMeta.text}`}>
                  <HealthIcon size={22} /> {healthMeta.label}
                </p>
              )}
              <p className="mt-2 text-xs leading-5 text-slate-600">{healthMeta.detail}</p>
            </div>
            <VolumeStatCard title="Last 24 hours" stats={overview?.last_24h} />
            <VolumeStatCard title="Last 7 days" stats={overview?.last_7d} />
          </div>
        )}

        <SectionCard
          variant="standard"
          accent="brand"
          icon={Mail}
          title="Emails that didn't go out"
          description="All time, newest first. Failed means the email server refused or errored; Blocked means the platform deliberately didn't send it. Click a row to see what to do."
          actions={
            failures?.total > 0 ? (
              <span className="rounded-full bg-red-100 px-2.5 py-1 text-xs font-bold text-red-700">{failures.total} in total</span>
            ) : null
          }
        >
          {failuresError ? (
            <ErrorState title="Unable to load recent failures" message={failuresError} onRetry={load} />
          ) : !loading && rows.length === 0 ? (
            <EmptyState icon={CheckCircle2} title="No failed emails" message="Every email the platform tried to send went out." />
          ) : (
            <>
              {commonCause && (
                <div className="mb-4 flex flex-wrap items-start justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
                  <div className="flex min-w-0 items-start gap-2.5">
                    <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-600" />
                    <div className="text-sm">
                      <p className="font-semibold text-amber-900">
                        {commonCause.count === rows.length ? "All" : `${commonCause.count} of the ${rows.length}`} emails listed
                        {totalPages > 1 ? " on this page" : ""}: {commonCause.cause.charAt(0).toLowerCase() + commonCause.cause.slice(1)}
                      </p>
                      <p className="mt-0.5 text-xs leading-5 text-amber-900/80">{commonCause.fix}</p>
                    </div>
                  </div>
                  {commonCause.key.startsWith("smtp_") && (
                    <Button size="sm" variant="secondary" icon={Send} onClick={() => setTestOpen(true)}>
                      Send test email
                    </Button>
                  )}
                </div>
              )}
              <DataTable
                columns={columns}
                data={rows}
                loading={loading}
                rowKey={(r) => r.id}
                onRowClick={(row) => setSelected(row)}
                minWidth={760}
              />
              {failures && failures.total > PAGE_SIZE && (
                <div className="mt-4">
                  <Pagination page={page} totalPages={totalPages} onPageChange={setPage}>
                    {failures.total} {failures.total === 1 ? "email" : "emails"} didn't go out
                  </Pagination>
                </div>
              )}
            </>
          )}
        </SectionCard>

        <EmailRecentSection />
      </div>

      <FailureDetailModal
        row={selected}
        onClose={() => setSelected(null)}
        onResend={handleResend}
        resending={selected ? resendingId === selected.id : false}
      />
      <TestEmailModal open={testOpen} onClose={() => setTestOpen(false)} />
    </div>
  );
}
