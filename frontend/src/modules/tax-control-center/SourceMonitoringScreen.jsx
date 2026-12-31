import { useCallback, useEffect, useId, useState } from "react";

import { Button, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { ACTION_HELP, ButtonHelp, FIELD_HELP, GuidedField, REJECT_START, plainError, useActions, useCountryChoice, useListTools } from "./guide";
import { canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import {
  checkSourceNow, closeSourceReview, createSourceMonitor, decideMonitorChange, listReviewDues, listSourceMonitors,
  listSourceReviews, markDueReviewed, proposeMonitorChange, raiseMonitorTier,
} from "./taxRegistryService";
import {
  InlineError, MUTED, PANEL, ReasonModal, STRONG, TaxStatusBadge, formatShortDateTime, humanize, usePeopleNames, useSuccessToast, errorNode,
} from "./shared";

import { platformRolesOf } from "../../config/roles";
import SmartReason from "../../components/SmartReason";
/* Phase 8 PR 5: official source monitoring. Detection only: a change opens a
 * review; formal evidence is still captured through the source register.
 * Fetched text and diffs are untrusted: shown as escaped plain text, never
 * as HTML. Changes that can weaken detection need a second person. */

const TIERS = [
  { value: "HIGH_VOLATILITY", label: "High volatility (daily)" },
  { value: "NATIONAL_VAT_GST", label: "National VAT/GST (weekly)" },
  { value: "RESEARCH_ONLY", label: "Research only (quarterly)" },
];
const WEAKEN = [
  { value: "LOWER_TIER", label: "Check less often" }, { value: "TO_MANUAL", label: "Switch to manual checks" },
  { value: "CHANGE_URL", label: "Change the URL" }, { value: "DISABLE", label: "Disable" }, { value: "DELETE", label: "Delete (history kept)" },
];
const DONE = {
  check: (r) => `Check: ${humanize(r.outcome).toLowerCase()}.${r.outcome === "CHANGED" ? " Next: look at the review below." : ""}`,
  raise: () => "Checked more often now.", approve: () => "Change approved. It is in effect now.", reject: () => "Change rejected. The source is checked as before.",
  close: () => "Review closed.", due: () => "Recorded. The next date is set.",
};
const RANK = { HIGH_VOLATILITY: 0, NATIONAL_VAT_GST: 1, RESEARCH_ONLY: 2 };
/** "National VAT/GST", not "National vat gst". */
export const TIER_LABEL = { HIGH_VOLATILITY: "High volatility", NATIONAL_VAT_GST: "National VAT/GST", RESEARCH_ONLY: "Research only" };
const tierLabel = (t) => TIER_LABEL[t] || humanize(t);

function AddMonitor({ onDone }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ title: "", monitoring_url: "", risk_tier: "NATIONAL_VAT_GST", handoff_ref: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e?.target ? e.target.value : e }));
  const submit = async () => {
    setBusy(true);
    setError(null);
    try { await createSourceMonitor({ ...form, handoff_ref: form.handoff_ref || undefined }); setOpen(false); onDone(); }
    catch (err) { setError(plainError(err, "Couldn't add the monitor.")); }
    finally { setBusy(false); }
  };
  return (
    <>
      <Button size="sm" className="max-sm:min-h-11" title={ACTION_HELP.monitor.add} onClick={() => setOpen(true)}>Monitor a source</Button>
      <FormModal open={open} onClose={() => setOpen(false)} onSubmit={submit} busy={busy} error={errorNode(error)}
                 title="Monitor an official source" submitLabel="Add"
                 description="https only, on an allowlisted official host. Detection only: nothing is published from it.">
        <FormGrid>
          <GuidedField label="Title" htmlFor={`${id}-t`} required><input autoComplete="off" id={`${id}-t`} className={FORM_CONTROL_CLASS} required value={form.title} onChange={set("title")} /></GuidedField>
          <GuidedField help={FIELD_HELP.handoff} label="Source reference (e.g. S11)" htmlFor={`${id}-r`}><input autoComplete="off" id={`${id}-r`} className={FORM_CONTROL_CLASS} value={form.handoff_ref} onChange={set("handoff_ref")} /></GuidedField>
        </FormGrid>
        <GuidedField help={"The official page to look at. It must start with https:// and be on an official site that we allow."} label="Monitoring URL" htmlFor={`${id}-u`} required><input autoComplete="off" id={`${id}-u`} type="url" className={FORM_CONTROL_CLASS} required value={form.monitoring_url} onChange={set("monitoring_url")} /></GuidedField>
        <GuidedField help={FIELD_HELP.risk_tier} label="Risk tier" htmlFor={`${id}-k`} required>
          <Select id={`${id}-k`} value={form.risk_tier} onChange={set("risk_tier")} options={TIERS} placeholder="" aria-label="Risk tier" />
        </GuidedField>
      </FormModal>
    </>
  );
}

function ProposeChange({ monitor, onDone }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ action: "LOWER_TIER", value: "", reason: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e?.target ? e.target.value : e }));
  const submit = async () => {
    setBusy(true);
    setError(null);
    try { await proposeMonitorChange(monitor.id, { action: form.action, reason: form.reason, value: form.value || undefined }); setOpen(false); onDone(); }
    catch (err) { setError(plainError(err, "Couldn't propose the change.")); }
    finally { setBusy(false); }
  };
  const needsValue = form.action === "LOWER_TIER" || form.action === "CHANGE_URL";
  return (
    <>
      <Button size="sm" title={ACTION_HELP.monitor.propose} onClick={() => setOpen(true)}>Propose change</Button>
      <FormModal open={open} onClose={() => setOpen(false)} onSubmit={submit} busy={busy} error={errorNode(error)}
                 title={`Propose a change to ${monitor.title}`} submitLabel="Propose"
                 description="These changes can weaken detection: a different reviewer or publisher decides.">
        <GuidedField help={"What you want to change about the checking of this source."} label="Change" htmlFor={`${id}-a`} required>
          <Select id={`${id}-a`} value={form.action} onChange={set("action")} options={WEAKEN} placeholder="" aria-label="Change" />
        </GuidedField>
        {needsValue && form.action === "LOWER_TIER" && (
          <GuidedField help={FIELD_HELP.risk_tier} label="New tier" htmlFor={`${id}-v`} required>
            <Select id={`${id}-v`} value={form.value} onChange={set("value")} aria-label="New tier"
                    options={TIERS.filter((t) => RANK[t.value] > RANK[monitor.risk_tier])} placeholder="Choose" />
          </GuidedField>
        )}
        {needsValue && form.action === "CHANGE_URL" && (
          <GuidedField label="New URL" htmlFor={`${id}-v`} required><input autoComplete="off" id={`${id}-v`} type="url" className={FORM_CONTROL_CLASS} required value={form.value} onChange={set("value")} /></GuidedField>
        )}
        <GuidedField label="Reason" htmlFor={`${id}-why`} required>
          <textarea autoComplete="off" id={`${id}-why`} className={FORM_CONTROL_CLASS} rows={3} required minLength={10} value={form.reason} onChange={set("reason")} />
          <SmartReason ask={open ? { staff: true, action: "request", type: "monitor_change", ids: [monitor.id], mode: form.action } : null} value={form.reason} onPick={(reason) => setForm((f) => ({ ...f, reason }))} />
        </GuidedField>
      </FormModal>
    </>
  );
}

/** The country a source reference starts with ("AU-10" → AU, "UK-01" → GB). A monitor has no country of its own. */
const refCountry = (m) => { const c = /^([A-Z]{2})-/.exec(String(m.handoff_ref || "").toUpperCase())?.[1]; return c === "UK" ? "GB" : c || null; };
const monitorStatus = (m) => (!m.enabled ? "SUSPENDED" : m.pending_change ? "IN_APPROVAL" : m.flapping ? "REVIEW_REQUIRED" : "ACTIVE");
const MONITOR_WORDS = { SUSPENDED: "Stopped", IN_APPROVAL: "Change proposed", REVIEW_REQUIRED: "Needs review", ACTIVE: "Checking" };

function Monitors({ user, monitors, dueCount = 0, reload }) {
  const nameOf = usePeopleNames();
  const toast = useSuccessToast();
  const actions = useActions({ onDone: reload, toast, done: (key, r) => DONE[key.split("-")[0]](r) });
  const { act } = actions;
  const [country, setCountry] = useCountryChoice();
  const reviewer = canWriteTaxRegistry(platformRolesOf(user));
  const decider = reviewer || canApproveTaxRegistry(platformRolesOf(user));
  const canDecide = (m) => Boolean(m.pending_change) && decider && user?.id !== m.pending_change.proposed_by;
  const tools = useListTools({
    items: monitors, noun: "monitored sources", country, setCountry, countryOf: refCountry, statusOf: monitorStatus, statusLabel: (s) => MONITOR_WORDS[s], needsMe: canDecide,
    searchText: (m) => `#${m.id} ${m.title} ${m.handoff_ref || ""} ${m.host || ""} ${tierLabel(m.risk_tier)}`,
  });
  const rejecting = actions.asking && monitors.find((m) => `reject-${m.pending_change?.id}` === actions.asking);
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className={`text-sm font-bold ${STRONG}`}>Monitored sources</h3>
        {reviewer && <AddMonitor onDone={reload} />}
      </div>
      <InlineError message={actions.error} />
      {monitors.length > 0 && tools.toolbar}
      {monitors.length > 0 && !tools.rows.length && <p className={`py-4 text-center text-sm ${MUTED}`}>No monitored source matches these filters.</p>}
      <ul className="space-y-2">
        {tools.rows.map((m) => (
          <li key={m.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className={`text-sm font-semibold ${STRONG}`}>{m.title}{m.handoff_ref ? ` (${m.handoff_ref})` : ""}</span>
              <span className="flex flex-wrap gap-1">
                {!m.enabled && <TaxStatusBadge status="SUSPENDED" />}
                {m.flapping && <TaxStatusBadge status="REVIEW_REQUIRED" />}
              </span>
            </div>
            <p className={`text-xs ${MUTED}`}>{m.host} · {tierLabel(m.risk_tier)} (every {m.cadence_hours} h) · {m.access_mode === "MANUAL_CHECK" ? "manual checks" : "automated"}
              {" "}· last {m.last_outcome ? humanize(m.last_outcome).toLowerCase() : "never checked"}{m.last_checked_at ? ` ${formatShortDateTime(m.last_checked_at)}` : ""} · next due {formatShortDateTime(m.next_check_due)}</p>
            {m.manual_reason && <p className="text-xs text-amber-900 dark:text-amber-200">Manual checks: {m.manual_reason}</p>}
            {m.flapping && (
              <p className="text-xs text-amber-900 dark:text-amber-200">
                Flapping: {m.dismissals} change(s) dismissed. Recent reasons: {m.recent_dismissal_reasons.join("; ")}
              </p>
            )}
            {m.pending_change && (
              <div className="mt-1 text-xs">
                <p className={`break-words ${STRONG}`}>Proposed by {nameOf(m.pending_change.proposed_by)}: {humanize(m.pending_change.action)}{m.pending_change.value ? ` → ${m.pending_change.value}` : ""} ({m.pending_change.reason})</p>
                {canDecide(m) ? (
                  <div className="mt-1 flex flex-wrap gap-2">
                    <Button size="sm" title={ACTION_HELP.monitor.reject} onClick={() => actions.ask(`reject-${m.pending_change.id}`, { text: "Keep detection as it is" })}>Reject change</Button>
                    <Button size="sm" variant="primary" loading={actions.busy === `approve-${m.pending_change.id}`} title={ACTION_HELP.monitor.approve}
                            onClick={() => act(`approve-${m.pending_change.id}`, () => decideMonitorChange(m.pending_change.id, true))}>Approve change</Button>
                  </div>
                ) : (
                  <p className={MUTED}>{user?.id === m.pending_change.proposed_by ? "You proposed it, so a different Tax Reviewer or Tax Publisher decides." : "A different Tax Reviewer or Tax Publisher decides."}</p>
                )}
              </div>
            )}
            {reviewer && m.enabled && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" loading={actions.busy === `check-${m.id}`} title={ACTION_HELP.monitor.check} onClick={() => act(`check-${m.id}`, () => checkSourceNow(m.id))}>Check now</Button>
                {RANK[m.risk_tier] > 0 && (
                  <Button size="sm" loading={actions.busy === `raise-${m.id}`} title={ACTION_HELP.monitor.raise} onClick={() => act(`raise-${m.id}`, () => raiseMonitorTier(m.id, TIERS[RANK[m.risk_tier] - 1].value))}>
                    Check more often
                  </Button>
                )}
                {!m.pending_change && <ProposeChange monitor={m} onDone={reload} />}
              </div>
            )}
          </li>
        ))}
      </ul>
      {/* 24 Dec 2026: scheduled revalidation reminders are not change monitoring; say so rather than "none". */}
      {!monitors.length && (dueCount ? (
        <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-100">
          Revalidation reminders only — no automatic change monitoring set up yet. {dueCount} source(s) have a revalidation
          date (listed under Revalidation due); none is checked for changes automatically.
        </p>
      ) : <p className={`text-sm ${MUTED}`}>No source is monitored yet.</p>)}
      {monitors.length > 0 && (
        <ButtonHelp items={[reviewer && ["Check now", ACTION_HELP.monitor.check], reviewer && ["Check more often", ACTION_HELP.monitor.raise], reviewer && ["Propose change", ACTION_HELP.monitor.propose],
          decider && ["Approve change", ACTION_HELP.monitor.approve], decider && ["Reject change", ACTION_HELP.monitor.reject]].filter(Boolean)} />
      )}
      <ReasonModal {...actions.dialog} busy={false} item={rejecting ? `#${rejecting.id} · ${rejecting.title}` : null} minLength={3} title={rejecting ? `Reject the change to ${rejecting.title}` : "Reject the change"} submitLabel="Reject change"
                   description={ACTION_HELP.monitor.reject} onCancel={actions.stopAsking}
                   onSubmit={(reason) => { const key = actions.asking; actions.stopAsking(); act(key, () => decideMonitorChange(Number(key.split("-")[1]), false, { reason }), reason); }} />
      {toast.element}
    </div>
  );
}

function Reviews({ user, reviews, reload }) {
  const toast = useSuccessToast();
  const actions = useActions({ onDone: reload, toast, done: () => DONE.close() });
  const asking = actions.asking && { id: Number(actions.asking.split("-")[1]), outcome: actions.asking.split("-")[0] };
  const [revisions, setRevisions] = useState({});             // review id -> typed source revision #
  const reviewer = canWriteTaxRegistry(platformRolesOf(user));
  const close = (id, outcome, reason) => actions.act(`${outcome}-${id}`, async () => (await closeSourceReview(id, { outcome, reason,
    ...(outcome === "EVIDENCE_CAPTURED" ? { source_revision_id: Number(revisions[id]) } : {}) })) || {}, reason);
  return (
    <div className="space-y-2">
      <h3 className={`text-sm font-bold ${STRONG}`}>Open reviews and reminders</h3>
      <InlineError message={actions.error} />
      <ul className="space-y-2">
        {reviews.map((r) => (
          <li key={r.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <p className={`text-sm font-semibold ${STRONG}`}>{humanize(r.kind)} #{r.id}{r.monitor_id ? ` · monitor #${r.monitor_id}` : ""}{r.rate_version_id ? ` · rate version #${r.rate_version_id}` : ""}</p>
            <p className={`text-xs ${MUTED}`}>Opened {formatShortDateTime(r.created_at)}</p>
            {r.diff && (
              /* Untrusted fetched text: React renders it escaped, as plain text. */
              <pre aria-label={`Changes in review ${r.id}`} className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-2 text-xs text-slate-800 dark:bg-slate-900 dark:text-slate-200">{r.diff}</pre>
            )}
            {reviewer && (
              <div className="mt-2 flex flex-wrap items-end gap-2">
                {r.kind === "SOURCE_CHANGED" ? (
                  <>
                    <label className="text-xs">
                      <span className={`block ${MUTED}`}>New source revision #</span>
                      <input autoComplete="off" className={FORM_CONTROL_CLASS} inputMode="numeric" aria-label={`Source revision for review ${r.id}`} value={revisions[r.id] || ""}
                             onChange={(e) => setRevisions((v) => ({ ...v, [r.id]: e.target.value }))} />
                    </label>
                    <Button size="sm" title={ACTION_HELP.monitor.dismiss} onClick={() => actions.ask(`DISMISSED-${r.id}`)}>Dismiss</Button>
                    <Button size="sm" variant="primary" title={ACTION_HELP.monitor.captured} disabled={!revisions[r.id]} onClick={() => close(r.id, "EVIDENCE_CAPTURED")}>Evidence captured</Button>
                  </>
                ) : (
                  <Button size="sm" variant="primary" title={ACTION_HELP.monitor.checked} onClick={() => actions.ask(`CHECKED-${r.id}`)}>Record check</Button>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
      {!reviews.length && <p className={`text-sm ${MUTED}`}>Nothing to review.</p>}
      {reviewer && reviews.length > 0 && (
        <ButtonHelp items={[["Evidence captured", `Type the number of the new source revision first. ${ACTION_HELP.monitor.captured}`], ["Dismiss", ACTION_HELP.monitor.dismiss], ["Record check", ACTION_HELP.monitor.checked]]} />
      )}
      {toast.element}
      <ReasonModal {...actions.dialog} help={asking ? { staff: true, action: "request", type: "source_review", ids: [asking.id], mode: asking.outcome } : null} busy={false} minLength={3}
                   title={asking?.outcome === "DISMISSED" ? "Dismiss this change" : "Record the check"}
                   description={asking?.outcome === "DISMISSED" ? "Say why it isn't a legal change; dismissals are counted per source." : "Note what you checked."}
                   submitLabel={asking?.outcome === "DISMISSED" ? "Dismiss" : "Record"} onCancel={actions.stopAsking}
                   onSubmit={(reason) => { const { id, outcome } = asking; actions.stopAsking(); close(id, outcome, reason); }} />
    </div>
  );
}

function Dues({ user, dues, reload }) {
  const toast = useSuccessToast();
  const actions = useActions({ onDone: reload, toast, done: () => DONE.due() });
  const reviewer = canWriteTaxRegistry(platformRolesOf(user));
  return (
    <div className="space-y-2">
      <h3 className={`text-sm font-bold ${STRONG}`}>Revalidation due</h3>
      <InlineError message={actions.error} />
      <ul className="space-y-1">
        {dues.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className={STRONG}>{d.label} <span className={MUTED}>({tierLabel(d.tier)}; due {formatShortDateTime(d.next_review_due)})</span></span>
            <span className="flex items-center gap-2">
              {d.overdue && <TaxStatusBadge status="REVIEW_REQUIRED" />}
              {reviewer && <Button size="sm" title={ACTION_HELP.monitor.reviewed} onClick={() => actions.ask(`due-${d.id}`)}>Mark reviewed</Button>}
            </span>
          </li>
        ))}
      </ul>
      {!dues.length && <p className={`text-sm ${MUTED}`}>No source has to be read again yet.</p>}
      <ReasonModal {...actions.dialog} help={actions.asking ? { staff: true, action: "request", type: "source_reviewed", ids: [Number(actions.asking.split("-")[1])] } : null} busy={false} minLength={3} title="Record the revalidation"
                   description={`What did you check? ${ACTION_HELP.monitor.reviewed}`} submitLabel="Mark reviewed" onCancel={actions.stopAsking}
                   onSubmit={(note) => { const key = actions.asking; actions.stopAsking();
                     actions.act(key, async () => (await markDueReviewed(Number(key.split("-")[1]), note)) || {}, note); }} />
      {toast.element}
    </div>
  );
}

export default function SourceMonitoringScreen({ user }) {
  const [data, setData] = useState({ monitors: [], reviews: [], dues: [] });
  const [error, setError] = useState(null);
  const load = useCallback(() => {
    Promise.all([listSourceMonitors(), listSourceReviews({ status: "OPEN" }), listReviewDues()])
      .then(([m, r, d]) => setData({ monitors: m?.items || [], reviews: r?.items || [], dues: d?.items || [] }))
      .catch((err) => setError(plainError(err, "Couldn't load source monitoring.")));
  }, []);
  useEffect(() => { load(); }, [load]);
  return (
    <section className={`${PANEL} space-y-6`} aria-labelledby="sources-mon-title">
      <div>
        <h2 id="sources-mon-title" className={`text-lg font-bold ${STRONG}`}>Source monitoring</h2>
        <p className={`text-sm ${MUTED}`}>Official sources are checked on their tier's cadence. A change opens a review; nothing is published from it. Capture the new evidence in the source register.</p>
      </div>
      <InlineError message={error} />
      <Monitors user={user} monitors={data.monitors} dueCount={data.dues.length} reload={load} />
      <Reviews user={user} reviews={data.reviews} reload={load} />
      <Dues user={user} dues={data.dues} reload={load} />
    </section>
  );
}
