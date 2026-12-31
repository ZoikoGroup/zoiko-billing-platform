import { useCallback, useEffect, useId, useState } from "react";

import { Button, Select } from "../../components/billing-ui";
import { canWriteTaxRegistry } from "./access";
import { getDrills, startDrill, stepDrill, stopDrill } from "./launchService";
import { InlineError, MUTED, PANEL, ReasonModal, STRONG, formatShortDateTime, useStepUp } from "./shared";

/* Item 246: rehearse Pause and Resume with two people, on one named test organization. The real switch is not used and no
 * other organization is touched. */

const ACT = { pause_approved: "Pause the test organization", checked_refused: "Check that new invoices are refused", resume_requested: "Ask to resume",
  resume_approved: "Resume the test organization", checked_working: "Check that new invoices work again" };
const NEEDS_REASON = ["pause_approved", "resume_requested", "resume_approved"];
const OVER = { done: "Finished", stopped: "Stopped", expired: "Expired: the pause ended by itself" };

export default function PauseDrill({ country, roles, onFinished }) {
  const id = useId();
  const [data, setData] = useState(null);
  const [org, setOrg] = useState("");
  const [asking, setAsking] = useState(null);               // {kind: "start"} | {kind: "step", drill} | {kind: "stop", drill}
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const stepUp = useStepUp("Pausing or resuming the test organization needs a fresh code.");
  const load = useCallback(() => getDrills(country).then(setData).catch((e) => setError(e?.message || "The rehearsals could not be loaded.")), [country]);
  useEffect(() => { setData(null); setError(null); setOrg(""); load(); }, [load]);
  const run = async (fn) => {
    setBusy(true); setError(null);
    try { const r = await fn(); if (r) { setAsking(null); await load(); if (r.state === "done") onFinished?.(); } }
    catch (e) { setError(e?.message || "The step could not be saved."); } finally { setBusy(false); }
  };
  const step = (d, reason) => run(() => stepUp.run((factor) => stepDrill(d.id, d.next, { ...(reason ? { reason } : {}), ...factor })));
  const submit = (reason) => (asking.kind === "start" ? run(() => startDrill(country, { organization_id: Number(org), reason }))
    : asking.kind === "stop" ? run(() => stopDrill(asking.drill.id, reason)) : step(asking.drill, reason));
  const items = data?.items || [];
  const open = items.find((d) => d.state === "open");
  return (
    <section className={PANEL} aria-label="Pause rehearsal" data-testid="pause-drill">
      <h2 className={`text-base font-semibold ${STRONG}`}>Pause rehearsal</h2>
      <p className={`text-xs ${MUTED}`}>{data?.notice || "Two people rehearse Pause and Resume on one test organization."}</p>
      {!asking && <InlineError message={error} />}
      {data && !open && canWriteTaxRegistry(roles) && (data.organizations.length ? (
        <div className="mt-3 flex flex-wrap items-end gap-2">
          <div className="min-w-0 flex-1 basis-60 sm:max-w-sm"><label htmlFor={id} className={`mb-1 block text-sm font-semibold ${STRONG}`}>Test organization</label>
            <Select id={id} value={org} placeholder="Choose…" onChange={(v) => setOrg(String(v))} options={data.organizations.map((o) => ({ value: String(o.id), label: o.name }))} /></div>
          <Button variant="primary" disabled={!org} onClick={() => setAsking({ kind: "start" })}>Start a rehearsal</Button>
        </div>
      ) : <p className="mt-3 text-sm">No test organization of this country is on automatic tax, so there is nothing to rehearse on yet.</p>)}
      {data && !open && !canWriteTaxRegistry(roles) && <p className="mt-3 text-sm">{items.length ? "No rehearsal is running." : "No rehearsal has been started."} A Tax Reviewer can start one.</p>}
      <ul className="mt-3 space-y-3">
        {items.map((d) => (
          <li key={d.id} data-testid={`drill-${d.id}`} className="rounded-xl border border-slate-200 p-3 text-sm dark:border-slate-700">
            <p className={`font-semibold ${STRONG}`}>{d.organization}{d.state !== "open" ? ` · ${OVER[d.state]}` : ""}</p>
            <ol className="mt-1 list-decimal space-y-1 pl-5">
              {d.log.map((s, i) => <li key={i} className="break-words">{s.label}: {s.by}, {formatShortDateTime(s.at)}{s.result ? <span className={`block text-xs ${MUTED}`}>{s.result}</span> : null}</li>)}
            </ol>
            {d.state === "open" && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                {d.can_do_next ? <Button size="sm" variant="primary" loading={busy && !asking} onClick={() => (NEEDS_REASON.includes(d.next) ? setAsking({ kind: "step", drill: d }) : step(d))}>{ACT[d.next]}</Button>
                  : <p className="font-medium text-amber-900 dark:text-amber-200">Next: {ACT[d.next]}. {d.reason_if_not}</p>}
                <Button size="sm" disabled={busy} onClick={() => setAsking({ kind: "stop", drill: d })}>Stop the rehearsal</Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      <ReasonModal open={Boolean(asking)} help={asking ? { staff: true, action: "request", type: "pause_drill", ids: [asking.kind === "start" ? Number(org) : asking.drill.id], mode: asking.kind } : null} busy={busy} error={error} minLength={10} onCancel={() => { setAsking(null); setError(null); }} onSubmit={submit}
        title={asking?.kind === "start" ? "Start a pause rehearsal" : asking?.kind === "stop" ? "Stop the rehearsal" : ACT[asking?.drill?.next] || ""} submitLabel={asking?.kind === "stop" ? "Stop" : asking?.kind === "start" ? "Ask for the pause" : "Continue"}
        description="Only the test organization is affected. Your name, the time and this reason are recorded." />
      {stepUp.modal}
    </section>
  );
}
