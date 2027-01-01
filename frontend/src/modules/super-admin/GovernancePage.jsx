import { reasonReady } from "../../utils/reasonRules";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  ShieldCheck,
  CheckCircle2,
  UserPlus,
  ArrowRightCircle,
  BellOff,
  KeyRound,
  Power,
  ShieldAlert,
  Eye,
  RefreshCw,
  AlertTriangle,
  Siren,
  Clock,
  ChevronDown,
  ArrowRight,
  Building2,
  Info,
} from "lucide-react";
import {
  listAttentionItems,
  acknowledgeAttentionItem,
  assignAttentionItem,
  transitionAttentionItem,
  suppressAttentionItem,
  getInvoiceFinalizationBreaker,
  setInvoiceFinalizationBreaker,
} from "../../service/commandCenterService";
import { PageHeader, Modal, Field, Button, SectionCard, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { ErrorState, Spinner, SuccessMessage, EmptyState } from "../../components/billing-shared";
import { ATTENTION_ACTIONS, formatDateTime } from "./constants";
import { useAuth } from "../../context/AuthContext";
import { useCommandCenter } from "../../context/CommandCenterContext";
import SmartReason from "../../components/SmartReason";

/**
 * Data Governance: the place a Super Admin handles problems the platform has
 * detected (the Attention queue), the platform-wide emergency stop for
 * invoicing, and the way into support access. Audit history and privileged
 * sessions have their own pages; this one links to them.
 *
 * `embedded` drops this page's own PageHeader (and its page padding) when it
 * is mounted as a tab inside the Audit & Evidence hub, which renders the
 * tab-aware header itself. Standalone routes (/super-admin/governance,
 * /super-admin/governance/data) keep a normal single header.
 */

// ── Plain-language vocabulary ────────────────────────────────────────────────

export const SEVERITY_INFO = {
  p0: { label: "Critical", code: "P0", badge: "bg-red-600 text-white", help: "Customers are affected now. Respond immediately." },
  p1: { label: "High", code: "P1", badge: "bg-orange-500 text-white", help: "Likely to affect customers soon. Respond within hours." },
  p2: { label: "Medium", code: "P2", badge: "bg-amber-400 text-slate-900", help: "Something is degraded. Handle today." },
  p3: { label: "Low", code: "P3", badge: "bg-slate-300 text-slate-800", help: "Worth a look when there is time." },
};

// The lifecycle an alert moves through, in the order an admin works it.
export const STATUS_INFO = {
  open: { label: "New", tone: "bg-red-50 text-red-700 ring-red-200", help: "Nobody has looked at it yet." },
  acknowledged: { label: "Seen", tone: "bg-amber-50 text-amber-800 ring-amber-200", help: "Someone has seen it but nobody owns it yet." },
  assigned: { label: "Owned", tone: "bg-blue-50 text-blue-700 ring-blue-200", help: "An admin has taken ownership." },
  mitigating: { label: "Fixing", tone: "bg-indigo-50 text-indigo-700 ring-indigo-200", help: "A fix is in progress." },
  monitoring: { label: "Watching", tone: "bg-cyan-50 text-cyan-800 ring-cyan-200", help: "A fix is in place; checking it holds." },
  resolved: { label: "Resolved", tone: "bg-emerald-50 text-emerald-700 ring-emerald-200", help: "Fixed and closed out." },
  closed: { label: "Closed", tone: "bg-slate-100 text-slate-600 ring-slate-200", help: "No longer tracked." },
  suppressed: { label: "Snoozed", tone: "bg-slate-100 text-slate-600 ring-slate-200", help: "Hidden for a while; it comes back automatically." },
};

const LIFECYCLE_STEPS = ["open", "acknowledged", "assigned", "mitigating", "monitoring", "resolved"];

// Where an alert came from, keyed by the backend's attention `source`.
const SOURCE_LABELS = {
  job_failure: "Background job",
  kill_switch: "Safety control",
  registration: "New sign-up",
  email_delivery: "Email delivery",
  financial_integrity: "Financial integrity check",
  ledger_reconciliation: "Payment reconciliation",
  platform_ledger_reconciliation: "Zoiko plan payment reconciliation",
  platform_payment: "Zoiko plan payment",
  stripe_dispute_lost: "Stripe dispute",
  plan_change: "Plan change",
  entitlement: "Feature limits",
  privileged_access: "Support access",
  break_glass: "Emergency access",
  break_glass_overdue: "Emergency access review",
  audit_integrity: "Audit trail integrity",
  security_detection: "Security monitoring",
  tax_monitoring: "Tax monitoring",
  tax_registry: "Tax registry",
  platform: "Platform",
};

export const sourceLabel = (source) =>
  SOURCE_LABELS[source] || String(source || "Platform").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

const RESOLUTION_SUGGESTIONS = [
  "Fixed the underlying problem",
  "Configuration corrected",
  "Job restarted and running",
  "Customer issue handled",
  "False alarm",
  "Duplicate of another alert",
  "No action needed",
];

function relativeTime(value) {
  if (!value) return null;
  const s = String(value);
  const iso = s.includes("T") && !/([zZ]|[+-]\d{2}:?\d{2})$/.test(s) ? `${s}Z` : s;
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return null;
  const diff = Date.now() - t;
  const future = diff < 0;
  const minutes = Math.round(Math.abs(diff) / 60000);
  const unit =
    minutes < 1 ? null
      : minutes < 60 ? `${minutes} min`
        : minutes < 1440 ? `${Math.round(minutes / 60)}h`
          : `${Math.round(minutes / 1440)}d`;
  if (!unit) return "just now";
  return future ? `in ${unit}` : `${unit} ago`;
}

const isPast = (value) => {
  if (!value) return false;
  const s = String(value);
  const iso = s.includes("T") && !/([zZ]|[+-]\d{2}:?\d{2})$/.test(s) ? `${s}Z` : s;
  return new Date(iso).getTime() < Date.now();
};

function SeverityBadge({ value }) {
  const info = SEVERITY_INFO[String(value || "").toLowerCase()] || SEVERITY_INFO.p3;
  return (
    <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-bold ${info.badge}`} title={`${info.code}: ${info.help}`}>
      {info.label}
    </span>
  );
}

function AttentionStatusBadge({ value }) {
  const info = STATUS_INFO[value] || { label: value, tone: "bg-slate-100 text-slate-600 ring-slate-200", help: "" };
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${info.tone}`} title={info.help}>
      {info.label}
    </span>
  );
}

// ── Dialogs ─────────────────────────────────────────────────────────────────

// Errors stay inside the dialog (and the dialog stays open) so a rejected
// action can be corrected and retried.
function useDialogSubmit(onSubmit, onClose) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const submit = async (...args) => {
    setBusy(true);
    setError(null);
    try {
      await onSubmit(...args);
      onClose();
    } catch (e) {
      setError(e?.message || "The action failed. Please try again.");
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, setError, submit };
}

function DialogError({ error }) {
  if (!error) return null;
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
      {error}
    </div>
  );
}

function ResolveModal({ open, item, onClose, onSubmit }) {
  const [code, setCode] = useState("");
  const { busy, error, setError, submit } = useDialogSubmit(onSubmit, onClose);
  useEffect(() => { if (open) { setCode(""); setError(null); } }, [open, setError]);
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Resolve this alert"
      description={item?.title}
      icon={CheckCircle2}
      size="sm"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button type="submit" form="resolve-attention-form" variant="primary" loading={busy} disabled={!code.trim()}>
            Resolve
          </Button>
        </>
      }
    >
      <form
        id="resolve-attention-form"
        className="space-y-4"
        onSubmit={(e) => { e.preventDefault(); if (code.trim()) submit(code.trim()); }}
      >
        <p className="text-xs text-slate-600">
          Only resolve once the problem is actually fixed. If the same problem happens again, the alert reopens on its own.
        </p>
        <Field label="How was it resolved?" htmlFor="resolution-code" required hint="Saved to the audit trail so others can see what was done.">
          <input
            id="resolution-code"
            list="resolution-suggestions"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="Pick a suggestion or describe the fix"
            className={FORM_CONTROL_CLASS}
          />
          <datalist id="resolution-suggestions">
            {RESOLUTION_SUGGESTIONS.map((s) => <option key={s} value={s} />)}
          </datalist>
        </Field>
        <div className="flex flex-wrap gap-1.5" aria-label="Suggested resolutions">
          {RESOLUTION_SUGGESTIONS.slice(0, 5).map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setCode(s)}
              className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${code === s ? "border-brand-300 bg-brand-50 text-brand-700" : "border-slate-200 text-slate-600 hover:border-slate-300"}`}
            >
              {s}
            </button>
          ))}
        </div>
        <DialogError error={error} />
      </form>
    </Modal>
  );
}

function SuppressModal({ open, item, onClose, onSubmit }) {
  const [reason, setReason] = useState("");
  const [minutes, setMinutes] = useState(60);
  const { busy, error, setError, submit } = useDialogSubmit(onSubmit, onClose);
  useEffect(() => { if (open) { setReason(""); setMinutes(60); setError(null); } }, [open, setError]);
  return (
    <Modal open={open} onClose={onClose} title="Snooze this alert" description={item?.title} icon={BellOff} size="sm"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button type="submit" form="suppress-attention-form" variant="danger" loading={busy} disabled={!reasonReady(reason)}>
            Snooze
          </Button>
        </>
      }
    >
      <form
        id="suppress-attention-form"
        className="space-y-4"
        onSubmit={(e) => { e.preventDefault(); if (reasonReady(reason)) submit(reason.trim(), minutes); }}
      >
        <p className="text-xs text-slate-600">
          Snoozing hides the alert for a set time, for example while a known fix is rolling out. It can't be permanent: the alert
          comes back as New when the time is up.
        </p>
        <Field label="Why are you snoozing it?" htmlFor="suppress-reason" required hint="Saved to the audit trail.">
          <textarea
            id="suppress-reason" rows={3} value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. Fix deploying, expected to clear within the hour"
            className={FORM_CONTROL_CLASS}
          />
          <SmartReason ask={open && item ? { staff: true, action: "request", type: "alert_snooze", ids: [item.id] } : null} value={reason} onPick={setReason} />
        </Field>
        <Field label="Snooze for" htmlFor="suppress-minutes">
          <select
            id="suppress-minutes" value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}
            className={FORM_CONTROL_CLASS}
          >
            <option value={30}>30 minutes</option>
            <option value={60}>1 hour</option>
            <option value={240}>4 hours</option>
            <option value={1440}>24 hours</option>
          </select>
        </Field>
        <DialogError error={error} />
      </form>
    </Modal>
  );
}

// ── Alert row ───────────────────────────────────────────────────────────────

function AttentionRow({ item, currentUserId, busyAction, onQuickAction, onResolve, onSuppress }) {
  const status = item.status;
  const busy = busyAction?.id === item.id;
  const isMine = Boolean(item.owner_user_id && item.owner_user_id === currentUserId);
  const owner = item.owner_user_id ? (isMine ? "Owned by you" : "Owned by another admin") : "No owner yet";

  // The response deadline that applies right now: acknowledge first, then fix.
  const deadline =
    status === "open" ? { at: item.sla_ack_deadline, what: "Respond" }
      : ["acknowledged", "assigned"].includes(status) ? { at: item.sla_mitigate_deadline, what: "Start fixing" }
        : null;
  const overdue = deadline?.at && isPast(deadline.at);

  return (
    <li className="flex flex-col gap-3 py-4 text-sm lg:flex-row lg:items-start lg:justify-between">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-1.5">
          <SeverityBadge value={item.severity} />
          <AttentionStatusBadge value={item.status} />
          {item.occurrence_count > 1 && (
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600" title="How many times the platform has detected this problem">
              Happened {item.occurrence_count} times
            </span>
          )}
          {deadline?.at && (
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${overdue ? "bg-red-50 text-red-700 ring-1 ring-red-200" : "bg-slate-50 text-slate-600 ring-1 ring-slate-200"}`}
              title={`${deadline.what} deadline: ${formatDateTime(deadline.at)}`}
            >
              <Clock size={11} aria-hidden="true" />
              {overdue ? `${deadline.what} deadline passed` : `${deadline.what} ${relativeTime(deadline.at)}`}
            </span>
          )}
        </div>
        <p className="mt-1.5 font-semibold text-slate-800">{item.title}</p>
        {item.description && <p className="mt-0.5 text-xs leading-relaxed text-slate-600">{item.description}</p>}
        <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-slate-500">
          <span title={item.source_key}>From: {sourceLabel(item.source)}</span>
          <span aria-hidden="true">·</span>
          <span title={formatDateTime(item.opened_at)}>Raised {relativeTime(item.opened_at) || formatDateTime(item.opened_at)}</span>
          <span aria-hidden="true">·</span>
          <span>{owner}</span>
          {item.organization_id && (
            <>
              <span aria-hidden="true">·</span>
              <Link to={`/super-admin/organizations/${item.organization_id}`} className="inline-flex items-center gap-1 font-semibold text-brand-600 hover:underline">
                <Building2 size={11} aria-hidden="true" /> View organization
              </Link>
            </>
          )}
        </p>
      </div>
      <div className="flex shrink-0 flex-wrap gap-1.5 lg:max-w-[22rem] lg:justify-end">
        {ATTENTION_ACTIONS.acknowledge.includes(status) && (
          <Button size="sm" variant="secondary" icon={CheckCircle2} loading={busy && busyAction.key === "ack"} disabled={busy}
            title="Let other admins know you've seen this"
            onClick={() => onQuickAction(item, "ack", () => acknowledgeAttentionItem(item.id), "Marked as seen")}>
            Acknowledge
          </Button>
        )}
        {ATTENTION_ACTIONS.assign.includes(status) && currentUserId && !isMine && (
          <Button size="sm" variant="secondary" icon={UserPlus} loading={busy && busyAction.key === "assign"} disabled={busy}
            title="Take ownership: you become responsible for fixing it"
            onClick={() => onQuickAction(item, "assign", () => assignAttentionItem(item.id, currentUserId), "You now own")}>
            Assign to me
          </Button>
        )}
        {ATTENTION_ACTIONS.mitigate.includes(status) && (
          <Button size="sm" variant="secondary" icon={ArrowRightCircle} loading={busy && busyAction.key === "mitigate"} disabled={busy}
            title="Record that a fix is in progress"
            onClick={() => onQuickAction(item, "mitigate", () => transitionAttentionItem(item.id, "mitigating"), "Fix in progress")}>
            Start fixing
          </Button>
        )}
        {ATTENTION_ACTIONS.monitor.includes(status) && (
          <Button size="sm" variant="secondary" icon={Eye} loading={busy && busyAction.key === "monitor"} disabled={busy}
            title="A fix is in place; keep an eye on it before resolving"
            onClick={() => onQuickAction(item, "monitor", () => transitionAttentionItem(item.id, "monitoring"), "Now watching")}>
            Watch
          </Button>
        )}
        {ATTENTION_ACTIONS.resolve.includes(status) && (
          <Button size="sm" variant="primary" icon={CheckCircle2} disabled={busy} title="The problem is fixed" onClick={() => onResolve(item)}>
            Resolve
          </Button>
        )}
        {ATTENTION_ACTIONS.suppress.includes(status) && (
          <Button size="sm" variant="ghost" icon={BellOff} disabled={busy} title="Hide it for a while; it comes back automatically" onClick={() => onSuppress(item)}>
            Snooze
          </Button>
        )}
      </div>
    </li>
  );
}

// ── Emergency stop (invoice-finalization circuit breaker) ─────────────────

// Toggling requires a reason every time (both pause and resume). Pausing also
// requires an incident reference: the server rejects one without it, because
// a platform-wide invoice stop must be tied to a tracked incident.
function BreakerToggleModal({ open, onClose, targetEnabled, onSubmit }) {
  const [reason, setReason] = useState("");
  const [incidentReference, setIncidentReference] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const engaging = targetEnabled === false;

  useEffect(() => {
    if (open) { setReason(""); setIncidentReference(""); setError(null); }
  }, [open]);

  async function handleSubmit(e) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSubmit(reason, incidentReference.trim());
      onClose();
    } catch (err) {
      setError(err?.message || "Couldn't change invoice finalization. Nothing was changed.");
    } finally {
      setBusy(false);
    }
  }

  const canSubmit = reasonReady(reason) && (!engaging || incidentReference.trim().length > 0);

  return (
    <Modal open={open} onClose={onClose} title={targetEnabled ? "Resume invoicing for all organizations?" : "Pause invoicing for all organizations?"} icon={targetEnabled ? Power : ShieldAlert} size="sm"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button type="submit" form="breaker-toggle-form" variant={targetEnabled ? "primary" : "danger"} loading={busy} disabled={!canSubmit}>
            {targetEnabled ? "Resume invoicing" : "Pause invoicing"}
          </Button>
        </>
      }
    >
      <form id="breaker-toggle-form" onSubmit={handleSubmit} className="space-y-4">
        <p className="text-sm text-slate-600">
          {targetEnabled
            ? "Every organization will be able to finalize and send invoices again."
            : "Every organization on the platform will immediately be unable to finalize new invoices. Invoices already issued are not affected. Use this only during an incident, e.g. a tax or pricing bug that would put wrong amounts on invoices."}
        </p>
        <Field label="Reason" htmlFor="breaker-reason" required hint="Saved to the audit trail.">
          <textarea id="breaker-reason" required rows={2} value={reason} onChange={(e) => setReason(e.target.value)}
            className={FORM_CONTROL_CLASS} />
          <SmartReason ask={open ? { staff: true, action: "request", type: "invoice_stop", mode: engaging ? "pause" : "resume" } : null} value={reason} onPick={setReason} />
        </Field>
        {engaging && (
          <Field
            label="Incident reference"
            htmlFor="breaker-incident"
            required
            hint="The ticket or incident this pause belongs to, so it can be traced later."
          >
            <input
              id="breaker-incident"
              required
              maxLength={100}
              value={incidentReference}
              onChange={(e) => setIncidentReference(e.target.value)}
              placeholder="INC-2026-014"
              className={FORM_CONTROL_CLASS}
            />
          </Field>
        )}
        <DialogError error={error} />
      </form>
    </Modal>
  );
}

function EmergencyStopCard() {
  const [state, setState] = useState(null);
  const [error, setError] = useState(null);
  const [modalTarget, setModalTarget] = useState(null);
  const load = useCallback(() => {
    setError(null);
    getInvoiceFinalizationBreaker().then(setState).catch((e) => setError(e?.message || "Failed to load."));
  }, []);
  useEffect(() => { load(); }, [load]);

  async function handleSubmit(reason, incidentReference) {
    const updated = await setInvoiceFinalizationBreaker(modalTarget, reason, incidentReference);
    setState(updated);
  }

  return (
    <SectionCard
      variant="standard"
      accent="slate"
      icon={Power}
      title="Emergency stop: invoice finalization"
      description="Stops every organization from finalizing invoices at once. For incidents only. Every change needs a reason and is recorded."
      actions={
        <Link to="/super-admin/kill-switch" className="inline-flex items-center gap-1 text-xs font-semibold text-brand-600 hover:underline">
          All safety controls <ArrowRight size={13} aria-hidden="true" />
        </Link>
      }
    >
      {error ? (
        <ErrorState message={error} onRetry={load} title="Couldn't load the emergency stop" />
      ) : !state ? (
        <Spinner />
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-3">
            <span className={`mt-1 h-2.5 w-2.5 shrink-0 rounded-full ${state.enabled ? "bg-emerald-500" : "bg-red-500"}`} aria-hidden="true" />
            <div>
              <p className={`text-base font-bold ${state.enabled ? "text-emerald-700" : "text-red-700"}`}>
                {state.enabled ? "Invoicing is running normally" : "Invoicing is paused for every organization"}
              </p>
              <p className="text-xs text-slate-500">
                {state.enabled
                  ? "Organizations can finalize and send invoices."
                  : "No organization can finalize new invoices until this is resumed."}
                {state.reason ? ` Last change: ${state.reason}` : ""}
              </p>
            </div>
          </div>
          <Button
            variant={state.enabled ? "danger" : "primary"}
            icon={state.enabled ? ShieldAlert : Power}
            onClick={() => setModalTarget(!state.enabled)}
          >
            {state.enabled ? "Pause invoicing" : "Resume invoicing"}
          </Button>
        </div>
      )}
      <BreakerToggleModal
        open={modalTarget !== null}
        targetEnabled={modalTarget}
        onClose={() => setModalTarget(null)}
        onSubmit={handleSubmit}
      />
    </SectionCard>
  );
}

// ── Page intro ──────────────────────────────────────────────────────────────

function PageGuide() {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600">
            <Info size={17} aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-sm font-bold text-slate-900">What this page is for</h2>
            <p className="mt-0.5 max-w-3xl text-xs leading-relaxed text-slate-600">
              The platform watches itself around the clock: failed background jobs, payment problems, email outages, security
              signals and more. When something needs a person, it raises an <strong>alert</strong> here. Work each alert until
              it's fixed, and use the <strong>emergency stop</strong> only if invoices must be halted for everyone.
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-brand-600 hover:bg-brand-50"
        >
          How alerts work <ChevronDown size={13} className={`transition ${open ? "rotate-180" : ""}`} aria-hidden="true" />
        </button>
      </div>

      {open && (
        <div className="mt-4 grid gap-4 border-t border-slate-100 pt-4 lg:grid-cols-2">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">An alert's journey</p>
            <ol className="mt-2 space-y-1.5">
              {LIFECYCLE_STEPS.map((key, i) => (
                <li key={key} className="flex items-start gap-2 text-xs">
                  <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[10px] font-bold text-slate-600">{i + 1}</span>
                  <span><AttentionStatusBadge value={key} /> <span className="text-slate-600">{STATUS_INFO[key].help}</span></span>
                </li>
              ))}
            </ol>
            <p className="mt-2 text-[11px] text-slate-500">
              A <strong>Snoozed</strong> alert is hidden for a set time and returns as New. If the same problem happens again after
              it's resolved, the alert reopens by itself.
            </p>
          </div>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">How urgent is it?</p>
            <ul className="mt-2 space-y-1.5">
              {Object.entries(SEVERITY_INFO).map(([key, info]) => (
                <li key={key} className="flex items-start gap-2 text-xs">
                  <span className={`inline-flex w-16 shrink-0 justify-center rounded-md px-2 py-0.5 text-[11px] font-bold ${info.badge}`}>{info.label}</span>
                  <span className="text-slate-600">{info.help}</span>
                </li>
              ))}
            </ul>
            <p className="mt-2 text-[11px] text-slate-500">
              Each alert has response deadlines based on its urgency. A passed deadline is shown in red.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}

function SummaryTile({ icon: Icon, label, value, hint, tone = "slate", to }) {
  const tones = {
    slate: "text-slate-900",
    red: "text-red-600",
    green: "text-emerald-700",
    amber: "text-amber-700",
  };
  const body = (
    <>
      <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
        <Icon size={14} aria-hidden="true" /> {label}
      </p>
      <p className={`mt-1 text-2xl font-extrabold ${tones[tone]}`}>{value}</p>
      {hint && <p className="mt-0.5 text-[11px] text-slate-500">{hint}</p>}
    </>
  );
  return to ? (
    <Link to={to} className="rounded-2xl border border-slate-200 bg-white p-5 transition hover:border-brand-300 hover:shadow-sm">{body}</Link>
  ) : (
    <div className="rounded-2xl border border-slate-200 bg-white p-5">{body}</div>
  );
}

const SEVERITY_FILTERS = [
  { key: "all", label: "All" },
  { key: "p0", label: "Critical" },
  { key: "p1", label: "High" },
  { key: "p2", label: "Medium" },
  { key: "p3", label: "Low" },
];

// ── Page ────────────────────────────────────────────────────────────────────

export default function GovernancePage({ embedded = false } = {}) {
  const { user } = useAuth();
  const { activeGrant, attentionCounts, refresh: refreshShell } = useCommandCenter();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [busyAction, setBusyAction] = useState(null);
  const [resolveItem, setResolveItem] = useState(null);
  const [suppressItem, setSuppressItem] = useState(null);
  const [severity, setSeverity] = useState("all");
  const [mineOnly, setMineOnly] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    listAttentionItems()
      .then((res) => setItems(res.items || []))
      .catch((e) => setError(e?.message || "Couldn't load alerts."))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => { load(); }, [load]);

  // Success notices clear themselves; errors stay until dismissed.
  useEffect(() => {
    if (!notice) return undefined;
    const id = setTimeout(() => setNotice(null), 5000);
    return () => clearTimeout(id);
  }, [notice]);

  const afterChange = (message) => {
    setNotice(message);
    load();
    refreshShell?.();
  };

  // A failed action is reported above the list; it never replaces the list
  // itself with a load-error screen (the list loaded fine).
  async function handleQuickAction(item, key, run, successLabel) {
    setBusyAction({ id: item.id, key });
    setActionError(null);
    try {
      await run();
      afterChange(`${successLabel}: ${item.title}`);
    } catch (e) {
      setActionError(e?.message || "The action failed. Please try again.");
    } finally {
      setBusyAction(null);
    }
  }

  // Most urgent first, then oldest first within the same urgency.
  const visibleItems = useMemo(
    () =>
      items
        .filter(
          (item) =>
            (severity === "all" || item.severity === severity) &&
            (!mineOnly || (user?.id && item.owner_user_id === user.id))
        )
        .sort((a, b) => String(a.severity).localeCompare(String(b.severity)) || String(a.opened_at).localeCompare(String(b.opened_at))),
    [items, severity, mineOnly, user?.id]
  );

  const severityCounts = useMemo(() => {
    const tally = { all: items.length, p0: 0, p1: 0, p2: 0, p3: 0 };
    for (const item of items) if (item.severity in tally) tally[item.severity] += 1;
    return tally;
  }, [items]);

  const openCount = attentionCounts?.total_open ?? items.length;
  const breachCount = attentionCounts?.sla_breaches ?? 0;
  const urgentCount = severityCounts.p0 + severityCounts.p1;
  const unownedCount = items.filter((i) => !i.owner_user_id).length;

  return (
    <div>
      {!embedded && (
        <PageHeader
          title="Data Governance"
          description="Alerts that need a person, the emergency stop for invoicing, and support access, all in one place."
          icon={ShieldCheck}
          accent="slate"
        />
      )}

      <div className={embedded ? "" : "mt-6"}>
        <PageGuide />
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryTile
          icon={AlertTriangle}
          label="Open alerts"
          value={openCount}
          tone={openCount > 0 ? "slate" : "green"}
          hint={openCount === 0 ? "Nothing needs attention" : `${unownedCount} without an owner`}
        />
        <SummaryTile
          icon={Siren}
          label="Critical or high"
          value={urgentCount}
          tone={urgentCount > 0 ? "red" : "slate"}
          hint="Handle these first"
        />
        <SummaryTile
          icon={Clock}
          label="Past their deadline"
          value={breachCount}
          tone={breachCount > 0 ? "red" : "slate"}
          hint="Not responded to or fixed in time"
        />
        <SummaryTile
          icon={KeyRound}
          label="Support access"
          value={activeGrant ? "Active" : "None"}
          tone={activeGrant ? "amber" : "slate"}
          hint={activeGrant ? "You have temporary access to a tenant →" : "Request temporary tenant access →"}
          to="/super-admin/support-access"
        />
      </div>

      {notice && <div className="mt-4"><SuccessMessage message={notice} onDismiss={() => setNotice(null)} /></div>}

      <SectionCard
        variant="standard"
        accent="slate"
        icon={AlertTriangle}
        title="Alerts"
        description="Problems the platform detected that need a person. Most urgent first."
        actions={
          <Button size="sm" variant="ghost" icon={RefreshCw} loading={loading} onClick={load}>
            Refresh
          </Button>
        }
        className="mt-6"
      >
        {actionError && (
          <div role="alert" className="mb-4 flex items-start justify-between gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
            <span>{actionError}</span>
            <button type="button" onClick={() => setActionError(null)} className="shrink-0 text-xs font-semibold hover:text-red-900">
              Dismiss
            </button>
          </div>
        )}

        {loading && items.length === 0 ? (
          <Spinner />
        ) : error ? (
          <ErrorState message={error} onRetry={load} title="Couldn't load alerts" />
        ) : items.length === 0 ? (
          <EmptyState
            icon={CheckCircle2}
            title="No open alerts"
            message="Everything the platform monitors is healthy. New problems appear here automatically as soon as they're detected."
          />
        ) : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
              <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter by urgency">
                {SEVERITY_FILTERS.map((f) => {
                  const active = severity === f.key;
                  return (
                    <button
                      key={f.key}
                      type="button"
                      aria-pressed={active}
                      title={f.key === "all" ? "Every open alert" : SEVERITY_INFO[f.key].help}
                      onClick={() => setSeverity(f.key)}
                      className={`rounded-full border px-3 py-1 text-xs font-semibold transition focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${
                        active ? "border-slate-800 bg-slate-800 text-white" : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"
                      }`}
                    >
                      {f.label} <span className="ml-1 opacity-70">{severityCounts[f.key]}</span>
                    </button>
                  );
                })}
              </div>
              <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-600">
                <input type="checkbox" checked={mineOnly} onChange={(e) => setMineOnly(e.target.checked)} className="h-4 w-4 rounded border-slate-300" />
                Only alerts I own
              </label>
            </div>
            {visibleItems.length === 0 ? (
              <p className="py-6 text-center text-sm text-slate-500">No alerts match these filters.</p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {visibleItems.map((item) => (
                  <AttentionRow
                    key={item.id}
                    item={item}
                    currentUserId={user?.id}
                    busyAction={busyAction}
                    onQuickAction={handleQuickAction}
                    onResolve={setResolveItem}
                    onSuppress={setSuppressItem}
                  />
                ))}
              </ul>
            )}
          </>
        )}
      </SectionCard>

      <div className="mt-6">
        <EmergencyStopCard />
      </div>

      <ResolveModal
        open={Boolean(resolveItem)}
        item={resolveItem}
        onClose={() => setResolveItem(null)}
        onSubmit={async (code) => {
          const target = resolveItem;
          await transitionAttentionItem(target.id, "resolved", code);
          afterChange(`Resolved: ${target.title}`);
        }}
      />
      <SuppressModal
        open={Boolean(suppressItem)}
        item={suppressItem}
        onClose={() => setSuppressItem(null)}
        onSubmit={async (reason, minutes) => {
          const target = suppressItem;
          await suppressAttentionItem(target.id, reason, minutes);
          afterChange(`Snoozed: ${target.title}`);
        }}
      />
    </div>
  );
}
